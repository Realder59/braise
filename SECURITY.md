# Security

**Reporting a problem.** Please open an issue. Issues are public, so describe the problem without giving a ready-made way to exploit
it. Braise is a one-person project: there is no guaranteed delay, and only the latest version is fixed.

**In short.** Braise has no account, no password and no server. On a Mac it opens no network port, and it sends nothing by itself. The
details below are in French.

# Les risques de Braise

Cette fiche dit ce qui pourrait mal tourner, ce qui protège, et ce qui est accepté en connaissance de cause. C'est une auto-évaluation :
personne d'extérieur n'a vérifié Braise, et aucun test d'intrusion n'a été fait.

## Ce dont on parle

Braise est un instrument, pour une personne, sur un ordinateur. Elle n'a ni compte, ni mot de passe, ni serveur. Sur Mac elle n'ouvre
aucun port réseau, et le seul lien qu'elle ouvre est la page d'envoi de SoundCloud, dans le navigateur.

Ce qui compte, dans l'ordre : les morceaux et les sons, l'ordinateur lui-même, et ce que les fichiers partagés disent du joueur.

## Ce qui pourrait arriver

| Risque | Gravité | Ce qui protège | Ce qui reste |
| --- | --- | --- | --- |
| L'ordinateur tombe en panne ou est volé | **Forte** | Rien dans Braise | Garde une copie de tes projets sur un autre disque |
| Coupure ou disque plein pendant un enregistrement | Forte | Le nouveau fichier ne remplace l'ancien qu'une fois complet (`files.py`) | Rien de connu |
| Un projet reçu cherche à exécuter du code | Forte | Un `.braise` est du JSON, lu comme des données. Aucun `eval`, aucun `pickle` dans Braise | Une faille du décodeur audio d'Apple, ou de FFmpeg sous Windows |
| Un projet reçu cherche à écrire ailleurs | Forte | Un son n'est rangé que sous un numéro de 40 chiffres et lettres, vérifié | Rien de connu |
| Un projet reçu cherche à remplir la mémoire ou le disque | Moyenne | Voir « Les limites » | Une image de pochette est lue par Qt, qui s'arrête à 256 Mio |
| Une bibliothèque a une faille | Moyenne | `uv.lock` fige chaque version et son empreinte ; `verify.py` cherche les failles connues | Une faille pas encore publiée |
| Un fichier partagé en dit trop | Faible | Vérifié : ni nom de compte ni chemin dans les projets fournis et dans un WAV exporté | Le moteur compilé livré **dans l'appli** contient le nom du compte du Mac : ne pas donner l'appli telle quelle |
| Le micro écoute sans qu'on le sache | Moyenne | Il n'est ouvert que tant que la source « Entrée » est choisie, jamais au lancement ; macOS demande un accord et montre son voyant orange. Rien ne sort du Mac, et seul ce qu'on met sur un pad est écrit | « Entrée » laissée allumée : les trente dernières secondes restent en mémoire, et s'effacent en quittant |
| Un autre programme du Mac modifie le moteur compilé | Faible | Seul le compte du joueur peut écrire dans ce dossier | Numba relit ce moteur avec `pickle` : qui peut y écrire peut faire exécuter du code. Il aurait déjà la main sur le compte |

## Les limites

| Fichier | Limite | Pourquoi ce chiffre |
| --- | --- | --- |
| Projet, jeu de pads | 384 Mio | Seize sons de trente secondes et tous les motifs pleins en font 250 |
| Réglages, langue | 16 Mio | Le plus gros fait moins de 100 Kio |
| Son joint à un projet | 5 minutes | Un pad en joue trente secondes, mais un projet peut en porter un plus long |
| Fichier audio choisi | 2 heures sur Mac | Il est déplié en entier avant de n'en garder que le début ; sous Windows, la lecture s'arrête d'elle-même |

Un fichier trop gros est refusé avec un message. Il n'est jamais effacé.

## Les règles à tenir

1. Aucun fichier ouvert n'est cru : tout ce qui vient d'un disque passe par `files.py`, avec une limite.
2. Rien ne s'exécute à partir d'un fichier de données.
3. Un programme extérieur se lance avec une liste d'arguments, jamais avec une phrase composée d'un texte reçu. La seule
   exception est l'ouverture de l'Explorateur, sous Windows.
4. Ce qui est téléchargé pour fabriquer Braise est comparé à une empreinte écrite dans le code.
5. Aucun secret dans le code ni dans l'historique.
6. Braise n'envoie rien d'elle-même. La relecture envoie à osv.dev le nom et la version des bibliothèques, rien d'autre.

## Quand une faille est trouvée

`uv run python scripts/verify.py` échoue et la nomme.

1. Regarder si Braise se sert de la partie touchée, et si elle est dans l'appli ou seulement dans la fabrication.
2. S'il y a un correctif : `uv lock --upgrade-package <nom>`, puis `scripts/verify.py --tout`, puis refaire l'appli.
3. S'il n'y en a pas : l'inscrire dans `[tool.uv.audit]` de `pyproject.toml`, avec la raison. L'audit la réclamera de
   nouveau dès qu'un correctif existera.

Acceptée aujourd'hui : Pillow 13.0.0 (CVE-2026-137940), qui ne sert qu'à dessiner l'icône et n'est pas dans l'appli.

L'audit ne voit ni macOS, ni le Python que le paquet Windows emporte : sa version est dans `scripts/build_windows.py`.

La liste des composants, au format CycloneDX, se fabrique à la demande :

    uv export --frozen --no-dev --format cyclonedx1.5 -o composants.json

## Par rapport au NIST

Le [SSDF 1.1](https://csrc.nist.gov/pubs/sp/800/218/final) (SP 800-218) est le texte qui convient à du code. Aucune
conformité n'est visée ni déclarée ; voici où se trouve chaque volet.

| Volet | Où |
| --- | --- |
| Préparer (PO) | Les règles ci-dessus, `pyproject.toml`, `scripts/verify.py` |
| Protéger le logiciel (PS) | git, `uv.lock`, liste des composants. Manque la signature Apple |
| Produire du code sûr (PW) | Cette fiche, bandit et ruff, les tests de fichiers piégés |
| Répondre aux failles (RV) | L'audit et « Quand une faille est trouvée » |

## Quand revoir cette fiche

Avant d'ajouter à Braise une connexion à un service, ou d'ouvrir un nouveau type de fichier.
