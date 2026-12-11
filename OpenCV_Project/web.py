import os
import cv2
from flask import Flask, render_template, Response, request, jsonify
import dobot_driver
import detection_gestuelle

app = Flask(__name__)


def gen_frames():
    """Génère le flux vidéo brut en continu (libère la caméra à la déconnexion)."""
    camera = cv2.VideoCapture(0, cv2.CAP_DSHOW)  # CAP_DSHOW : ouverture rapide sous Windows
    camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    try:
        while True:
            success, frame = camera.read()
            if not success:
                break
            frame = cv2.resize(frame, (640, 480))
            ret, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
            frame = buffer.tobytes()
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + frame + b'\r\n')
    finally:
        camera.release()


def gen_frames_gesture():
    """Génère le flux vidéo analysé par MediaPipe avec détection de gestes en temps réel."""
    camera = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    try:
        while True:
            success, frame = camera.read()
            if not success:
                break
            frame, label, cmd = detection_gestuelle.traiter_frame(frame, send_to_dobot=True)
            frame = cv2.resize(frame, (640, 480))
            ret, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
            frame_bytes = buffer.tobytes()
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
    finally:
        detection_gestuelle.arreter_robot()
        camera.release()


# ==========================================
# ROUTES DES PAGES WEB (TEMPLATES)
# ==========================================

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/manual')
def manual():
    return render_template('manual.html')


@app.route('/text')
def text_mode():
    return render_template('text.html')


@app.route('/voice')
def voice_mode():
    return render_template('voice.html')


@app.route('/gesture')
def gesture_mode():
    return render_template('gesture.html')


@app.route('/image')
def image_mode():
    return render_template('image.html')


@app.route('/video_feed')
def video_feed():
    return Response(gen_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')


@app.route('/video_feed_gesture')
def video_feed_gesture():
    return Response(gen_frames_gesture(), mimetype='multipart/x-mixed-replace; boundary=frame')


# ==========================================
# ROUTES DE PILOTAGE RÉEL (LIAISON DOBOT)
# ==========================================

@app.route('/api/gesture/toggle', methods=['POST'])
def api_gesture_toggle():
    data = request.get_json(silent=True) or {}
    enabled = data.get('enabled')
    new_state = detection_gestuelle.toggle_gesture_control(enabled)
    return jsonify({"enabled": new_state})


@app.route('/api/gesture/status')
def api_gesture_status():
    return jsonify(detection_gestuelle.get_gesture_status())

@app.route('/api/move', methods=['POST'])
def api_move():
    data = request.get_json(silent=True) or {}
    return jsonify(dobot_driver.move_relative(data.get('axis'), data.get('step', 0)))


@app.route('/api/status')
def api_status():
    return jsonify(dobot_driver.get_status())


@app.route('/api/jog/start', methods=['POST'])
def api_jog_start():
    data = request.get_json(silent=True) or {}
    return jsonify(dobot_driver.jog_start(data.get('axis'), data.get('dir', 1)))


@app.route('/api/jog/beat', methods=['POST'])
def api_jog_beat():
    return jsonify(dobot_driver.jog_beat())


@app.route('/api/jog/stop', methods=['POST'])
def api_jog_stop():
    return jsonify(dobot_driver.jog_stop())


@app.route('/api/speed', methods=['POST'])
def api_speed():
    data = request.get_json(silent=True) or {}
    return jsonify(dobot_driver.set_speed(data.get('ratio')))


@app.route('/api/effector', methods=['POST'])
def api_effector():
    data = request.get_json(silent=True) or {}
    return jsonify(dobot_driver.effector(data.get('tool'), data.get('on')))


@app.route('/api/stop', methods=['POST'])
def api_stop():
    return jsonify(dobot_driver.emergency_stop())


@app.route('/api/text', methods=['POST'])
def api_text():
    data = request.get_json()
    cmd = data.get('command')
    return jsonify({"status": f"Ordre textuel '{cmd}' transmis au bras robotisé."})


if __name__ == '__main__':
    print("Initialisation de la liaison avec le Dobot...")
    dobot_driver.init_dobot()

    # debug=False obligatoire : le reloader relancerait le script et rouvrirait COM4
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)
