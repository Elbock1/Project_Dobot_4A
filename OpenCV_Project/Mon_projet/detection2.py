
import cv2 as cv

modele = cv.imread("cap2_im.png", cv.IMREAD_GRAYSCALE)

if modele is None:
    raise FileNotFoundError(
        "Impossible de charger cap2_im.png. Vérifie son emplacement."
    )

# Réduire le modèle à 25 % de sa taille initiale
modele = cv.resize(
    modele,
    None,
    fx=0.5,
    fy=0.5,
    interpolation=cv.INTER_AREA
)

h, w = modele.shape

# Ouvrir la webcam de l'ordinateur.
# L'indice 0 correspond généralement à la webcam principale.
cap = cv.VideoCapture(0)

cap.set(cv.CAP_PROP_FRAME_WIDTH, 1280)
cap.set(cv.CAP_PROP_FRAME_HEIGHT, 720)

# Vérifier que la webcam est accessible.
if not cap.isOpened():
    raise RuntimeError("Impossible d'ouvrir la webcam.")

seuil = 0.8


try:
    while True:

        # Lire une image du flux vidéo.
        # succes indique si la capture a réussi.
        # frame contient l'image capturée en couleur.
        succes, frame = cap.read()

        # Arrêter la boucle si la capture échoue.
        if not succes:
            print("Impossible de lire l'image vidéo.")
            break

        # Convertir l'image capturée en niveaux de gris.
        image_video = cv.cvtColor(frame, cv.COLOR_BGR2GRAY)

        # Vérifier que le modèle est plus petit que l'image vidéo.
        hauteur_video, largeur_video = image_video.shape

        print("Dimensions du modèle :", modele.shape)
        print("Dimensions de la webcam :", hauteur_video, largeur_video)

        if h > hauteur_video or w > largeur_video:
            cv.putText(
                frame,
                "Modele trop grand pour l'image video",
                (20, 40),
                cv.FONT_HERSHEY_SIMPLEX,
                0.7,
                (0, 0, 255),
                2
            )

            cv.imshow("Detection en direct", frame)

            # Appuyer sur q pour quitter.
            if cv.waitKey(1) & 0xFF == ord("q"):
                break

            continue

        

        # Rechercher le modèle dans l'image vidéo actuelle.
        # OpenCV compare le modèle à toutes les positions possibles.
        resultat = cv.matchTemplate(
            image_video,
            modele,
            cv.TM_CCOEFF_NORMED
        )

        # Récupérer le meilleur score et sa position.
        _, score_max, _, position_max = cv.minMaxLoc(resultat)

        # Vérifier si la meilleure correspondance atteint le seuil.
        if score_max >= seuil:

            # Déterminer le coin supérieur gauche du rectangle.
            coin_haut_gauche = position_max

            # Calculer le coin inférieur droit du rectangle.
            coin_bas_droit = (
                position_max[0] + w,
                position_max[1] + h
            )

            # Dessiner un rectangle vert autour de l'objet détecté.
            cv.rectangle(
                frame,
                coin_haut_gauche,
                coin_bas_droit,
                (0, 255, 0),
                2
            )

            # Afficher le message de détection et le score.
            cv.putText(
                frame,
                f"Objet detecte : {score_max:.2f}",
                (20, 35),
                cv.FONT_HERSHEY_SIMPLEX,
                0.8,
                (0, 255, 0),
                2
            )

        else:
            # Si le score est inférieur au seuil, signaler
            # que l'objet n'a pas été détecté avec suffisamment
            # de ressemblance.
            cv.putText(
                frame,
                f"Objet non detecte : {score_max:.2f}",
                (20, 35),
                cv.FONT_HERSHEY_SIMPLEX,
                0.8,
                (0, 0, 255),
                2
            )

        # Afficher l'image vidéo avec les informations de détection.
        cv.imshow("Detection en direct", frame)

        # Attendre 1 ms et vérifier si la touche q a été pressée.
        if cv.waitKey(1) & 0xFF == ord("q"):
            break

finally:
    # Libérer la webcam, même si une erreur survient.
    cap.release()

    # Fermer toutes les fenêtres OpenCV.
    cv.destroyAllWindows()
