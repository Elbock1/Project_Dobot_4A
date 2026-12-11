import qrcode

# Remplace par l'adresse IP réelle de ton Raspberry Pi sur le réseau local
url_interface = "http://10.167.51.219:5000" 

img = qrcode.make(url_interface)
img.save("qrcode_dobot.png")
print("QR code généré avec succès !")