
import cv2 as cv
import numpy as np

# Charger l'image générale en niveaux de gris.
# C'est l'image dans laquelle nous recherchons l'objet.
image_general = cv.imread("im_gen.jpg", cv.IMREAD_GRAYSCALE)

# Charger l'image modèle en niveaux de gris.
# C'est l'image de l'objet que nous voulons détecter.
image_a_detecter = cv.imread("cap_im.png", cv.IMREAD_GRAYSCALE)

# Vérifier que l'image générale a bien été chargée.
if image_general is None:
    raise FileNotFoundError("Impossible de charger im_gen.jpg")

# Vérifier que l'image modèle a bien été chargée.
if image_a_detecter is None:
    raise FileNotFoundError("Impossible de charger cap_im.png")

# Récupérer la hauteur et la largeur de l'image modèle.
h, w = image_a_detecter.shape

# Récupérer la hauteur et la largeur de l'image générale.
H, W = image_general.shape

# Vérifier que l'image modèle peut tenir dans l'image générale.
if h > H or w > W:
    raise ValueError(
        "L'image à détecter doit être plus petite que l'image générale."
    )

# Rechercher l'image modèle dans l'image générale.
# OpenCV compare le modèle avec les différentes zones de l'image.
# TM_CCOEFF_NORMED renvoie un score de correspondance normalisé.
result = cv.matchTemplate(image_general, image_a_detecter, cv.TM_CCOEFF_NORMED)

# Récupérer le score maximal et sa position.
# max_val : meilleur score de correspondance.
# max_loc : coordonnées (x, y) de la meilleure correspondance.
min_val, max_val, min_loc, max_loc = cv.minMaxLoc(result)

# Afficher le meilleur score obtenu.
print(f"Score de correspondance : {max_val:.3f}")

# Fixer le score minimal requis pour valider la détection.
# Ici, 0.8 signifie que le score doit être supérieur ou égal à 80 %.
seuil = 0.8

# Charger l'image générale en couleur pour afficher le rectangle vert.
image_resultat = cv.imread("im_gen.jpg")

# Vérifier que l'image couleur a bien été chargée.
if image_resultat is None:
    raise FileNotFoundError("Impossible de recharger im_gen.jpg")

# Vérifier si le meilleur score atteint le seuil fixé.
if max_val >= seuil:

    # Afficher un message de confirmation dans la console.
    print("Objet détecté avec une correspondance suffisante !")

    # Déterminer le coin supérieur gauche de la zone détectée.
    top_left = max_loc

    # Calculer le coin inférieur droit du rectangle.
    bottom_right = (top_left[0] + w, top_left[1] + h)

    # Dessiner un rectangle vert autour de la correspondance.
    # (0, 255, 0) représente le vert dans le format BGR d'OpenCV.
    # La valeur 2 définit l'épaisseur du contour en pixels.
    cv.rectangle( image_resultat, top_left, bottom_right,(0, 255, 0), 2)

else:

    # Si le score est inférieur au seuil, ne pas dessiner de rectangle.
    print(
        f"Objet non détecté : score inférieur au seuil de {seuil:.1f}"
    )

# Afficher l'image générale, avec le rectangle si la détection est validée.
cv.imshow("Image generale avec detection", image_resultat)

# Attendre qu'une touche du clavier soit pressée.
cv.waitKey(0)

# Fermer toutes les fenêtres ouvertes par OpenCV.
cv.destroyAllWindows()
