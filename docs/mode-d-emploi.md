# Braise, le mode d'emploi

Groovebox pour Mac et Windows, écrite en Python : huit voix de batterie, deux basses acides et deux synthés à deux
oscillateurs, calculés en direct, plus seize pads pour tes propres sons. Le tout se joue dans une vue Live, se compose
dans un séquenceur de seize à soixante-quatre pas, et s'arrange en morceau.

## Lancer

Il faut un Mac et [uv](https://docs.astral.sh/uv/), qui installe lui-même Python 3.13 et les bibliothèques. Depuis le dossier du projet :

    uv run python -m braise

La première fois, le moteur du son se compile : compte quelques minutes. Ensuite, le son est prêt une seconde après l'ouverture.
`bash scripts/build_app.sh` fabrique une appli autonome, `dist/Braise.app`, que tu peux glisser dans le dossier Applications. Elle n'est pas
signée par Apple, et son moteur compilé contient le nom de ton compte : elle est faite pour l'ordinateur qui l'a fabriquée.

Braise se rouvre là où tu l'as laissée. Si un autre projet prend la place d'un travail jamais enregistré, Cmd+Z le ramène ; et
même après avoir quitté, il reste dans `~/Library/Application Support/Braise/session.precedente.braise`.

Pour Windows, `uv run --with pefile python scripts/build_windows.py` assemble depuis un Mac `dist/Braise-Windows.zip`, avec tout dedans.
Cet installateur n'a jamais été essayé sur un vrai PC. Les raccourcis Cmd y deviennent Ctrl.

## La vue Live

C'est elle qui s'ouvre au lancement (Cmd + J pour y revenir). À gauche, une grille de seize pas sur seize rangées ; à
droite, l'instrument choisi, avec tous ses réglages en grand. Les deux montrent toujours la même ligne : flèches gauche
et droite pour passer d'une basse ou d'un synthé à l'autre.

La grille a trois faces (Tab) : **Notes**, les seize notes de la gamme ; **Pistes**, tout le motif d'un coup d'œil ;
**Pads**, les seize pads. La gamme est devinée d'après tes motifs et se change au menu à côté ; le morceau garde alors ton
choix. Une note écrite hors de la gamme reste jouée, et se voit comme un trait entre deux rangées.

Les seize touches `AZERTYUI` et `QSDFGHJK` changent de rôle :

| Touche | Rôle | Ce qu'elles font |
| --- | --- | --- |
| O | Poser | les pas de la rangée choisie, que les flèches haut et bas déplacent ; Maj pour accentuer |
| P | Boucler | les pas tenus tournent seuls, puis tout revient à sa place : la ligne seule en Notes, tout le motif ailleurs |
| L | Jouer | des notes toujours dans la gamme, du grave (Q) à l'aigu (I), ou les percussions ; enregistrées si le bouton rouge est allumé |
| M | Transposer | la séquence entière change de hauteur, sans que ses notes soient réécrites ; A la rend telle quelle |
| Ù | Couper | les treize pistes |
| $ | Le sol | en bas, les huit sols ; en haut, A Z E R attachent chaque ligne au sol ou la libèrent |
| ) | Lancer | choisir les pistes que visera le prochain motif lancé : les treize, puis H toute la batterie, J les quatre lignes ; K rappelle tout le monde |

| Autre touche | Effet |
| --- | --- |
| 1 à 8 | lancer un motif, à la mesure ou à la fin de celui qui joue |
| 9 et 0 | montrer les huit motifs d'avant, les huit d'après : il y en a trente-deux, et le double dans une longue impro |
| Cmd + K | la table de mixage, un aller-retour ; la transposition et les gestes continuent |
| W X C V B N , ; | bégaiement, frein, écho, sans graves, silence : tant que la touche est tenue |
| : | boucler mes gestes |
| = | effacer les gestes du motif |
| Échap | tout lâcher : effets, filtre, boucle de pas, transposition, sol, pistes lancées à part |

**Le sol qui bouge.** Une note tient, et l'accord change dessous : la même mélodie devient plus sombre ou s'ouvre sans qu'on la touche.
En bas de la vue, l'onglet « Le sol » a huit touches, une par degré de la gamme, avec la note sur laquelle chacune se pose. Les lignes
allumées dessous (les deux basses, au départ) s'y déplacent en restant dans la gamme ; les autres tiennent leur note. Une basse qui dure
glisse vers son nouveau sol au lieu de repartir. La même touche une seconde fois, « I » ou Échap ramènent chez soi. Ce que tu joues à la
main ne bouge jamais.

Avec « Boucler mes gestes », chaque sol se cale sur le temps et la suite se répète toute seule : quatre mesures, même sur un motif d'une
seule. Un point rouge marque les sols par où elle passe, un clic droit l'efface. « À la mesure » vaut aussi pour le sol. En mineur
harmonique, le sol marche sur la gamme mineure naturelle : sa septième note haute appelle la tonique, elle ne porte pas d'accord.
Dans une impro gardée, il devient un mouvement du morceau, qui se retouche. Ses touches s'associent à un contrôleur MIDI.

**Les pistes lancées séparément.** Le mode « Lancer » remplace la grille par un tableau : une rangée par piste, une colonne par motif, avec un
aperçu de ce qui y est écrit. Un clic sur une case lance ce motif sur cette seule piste, à la mesure ou à la fin de sa propre boucle selon
le réglage du haut. La piste reste ensuite sur son motif pendant que tu lances les autres. Une case pleine joue à part, une case cerclée
suit. Pour garder une piste là où elle est pendant que le reste change, clique sur sa case cerclée : sa boucle continue sans repartir du
début. La même case encore une fois, un clic droit sur la rangée, ou « Tous ensemble » la ramènent ; elle retombe alors en place avec les autres.

Au clavier, touche les pistes à changer, puis un chiffre : elles seules prennent ce motif, et restent choisies pour le suivant. Tiens la
touche d'une piste pendant que tu tapes le chiffre, et le choix s'oublie quand tu la lâches. La première rangée du tableau lance toute la
batterie d'un coup.

Partout, chaque piste montre le motif qu'elle joue : ce que tu écris, enregistres ou boucles va dans celui-là, et ses gestes bouclés
viennent avec lui. « Copier » prend ce que tu entends, pistes à part comprises : colle-le dans un motif vide pour garder une bonne
combinaison. Les cases s'associent à un contrôleur MIDI, ce qui convient bien à une grille de pads.

**Les gestes bouclés.** Allume « Boucler mes gestes », lance la lecture et tourne un bouton : son mouvement se répète à
chaque tour du motif et se dessine en anneau autour de lui. Le trait blanc reste le centre du geste : éteins « Boucler
mes gestes » et tourne le bouton pour déplacer tout le mouvement. Un clic droit efface celui d'un bouton. Chaque motif
garde les siens, seize au plus.

**Le fondu.** En haut de l'instrument : son premier son à gauche, un second à droite, et entre les deux une glissière qui
fait passer tous les boutons de l'un à l'autre. Les choix (ondes, mono ou poly...) basculent à mi-chemin. Chaque bouton
règle toujours ce qui s'entend : c'est le son le plus proche qui change. « Le son que j'entends », dans le menu de droite,
retient un réglage trouvé à la main ; « Garder ce son... », dans celui de gauche, en garde un trouvé entre les deux. Le
fondu se boucle comme n'importe quel bouton, et se dessine aussi dans un morceau.

**Les macros.** Quatre gros boutons, en bas à gauche, qui en poussent d'autres. Appuie sur « Lier » : la macro va à fond ; tourne
les boutons qu'elle doit pousser jusqu'où elle doit les mener, chacun dans le sens que tu veux, puis appuie encore sur « Lier ». Un
trait fin autour d'un bouton montre le chemin qu'elle lui fera faire. Un double-clic pendant qu'on lie délie ce bouton ; un clic droit sur
la macro la nomme, ou délie tout. Une macro peut pousser un fondu, des boutons de plusieurs instruments, les effets ; elle se boucle comme
un geste, se dessine dans un morceau et s'associe à un bouton d'un contrôleur MIDI. Elle appartient au morceau.

**La pression du doigt.** Elle n'agit qu'en vue Live, sur le trackpad d'un Mac. Tiens un bouton et appuie plus fort, jusqu'à sentir un
deuxième clic. Au-delà, le bouton monte avec ton doigt et revient quand tu relâches. Tu peux glisser en même temps. Sur une macro, la
pression pousse d'un coup tout ce qui lui est lié. Avec « Boucler mes gestes », ce que fait le doigt se répète. Les niveaux et le volume
général n'y réagissent pas, ni les choix, ni un bouton qu'on règle pour un seul pas. Le bouton « Pression », en haut de l'instrument, la
coupe et la remet d'un clic. Glisse dessus vers le haut ou le bas pour régler sa force, de 5 à 100 % : c'est la part de sa course dont
monte un bouton quand tu appuies à fond, un quart au départ. Braise retient ton choix. Il faut que « Clic forcé et retour tactile » soit
activé dans Réglages Système > Trackpad.

**L'ondulation (LFO)** a six formes et peut suivre le tempo, de quatre mesures à un seizième. Son bouton Volume fait
trembler le son ; avec la forme Carré, il le hache.

**L'arpège** joue une à une les notes de l'accord écrit, aussi longtemps que ses pas sont liés, ou de celui que tu tiens
au clavier : il se cale alors sur la grille, et démarre tout seul à l'arrêt. Il marche en Mono comme en Poly.

**Revenir** rend à l'instrument le son qu'il avait en arrivant dans la vue Live. En la quittant, effets, coupures en
attente, transposition, sol tenu, pistes à part et partenaire s'annulent ; les pas, les sons et les gestes restent.

### Le partenaire

Une seconde 303 écoute la tienne et lui répond. Cmd + T, ou la grande touche de l'onglet **Partenaire**, en bas de la vue Live : il entre à la
barre suivante et joue sur la Basse 2. Une seconde fois, il s'en va, et la Basse 2 reprend ses notes.

| Façon de répondre | Ce qu'il fait |
| --- | --- |
| Répond | il écoute une phrase et répond pendant la suivante : même rythme, même début, puis il revient sur ta note la plus jouée |
| Duel | pareil, mais ta ligne se tait pendant qu'il répond |
| Écho | il redit ce que tu viens de jouer, une demi-mesure plus tard |
| Miroir | il joue en même temps que toi, et descend quand tu montes |
| Comble | il ne joue que là où tu te tais |

- **Liberté** : à zéro, il s'en tient à ce qu'il entend et ne change jamais d'idée. Plus haut, il change une note, un accent ou un glissé, et
  renouvelle sa réponse toutes les huit, quatre ou deux fois.
- **Bavard** : à la moitié, il joue autant que toi ; moins en dessous, plus au-dessus.
- **Écoute** : la ligne qu'il suit, écrite dans le motif ou jouée à la main. S'il écoute la Basse 2, c'est la Basse 1 qui répond.
- **Hauteur** : une octave plus grave, la même, ou une octave plus aiguë.
- **Autre idée** : il répond autrement, tout de suite.
- **Garder** : écrit sa réponse dans le motif, sur la basse qu'il jouait, puis il s'en va. En duel, ta ligne garde aussi ses silences. Cmd + Z
  annule.
- **Son de 303** : lui donne un son proche du tien, avec l'autre onde, plus court et un peu plus ouvert. Sans cela, il joue avec celui de la
  Basse 2. Cmd + Z annule.

Il reste dans la gamme affichée et suit le sol, les transpositions et les changements de motif. Il écrit dans un motif vide, le dernier de
préférence, et le rend en partant : rien de ce qu'il joue ne s'enregistre avec le projet, sauf ce que tu gardes. « Garder l'impro » retient
tout ce qu'il a joué. Il s'en va quand tu quittes la vue Live, ou avec Échap, et ne joue pas pendant un morceau. Ses touches s'associent à
un contrôleur MIDI, sauf Liberté et Bavard.

### Garder une impro

Braise retient tout ce que tu joues, sans que tu aies à enregistrer quoi que ce soit : les motifs lancés, les coupures, les boutons
tournés, les macros, les effets de scène, le filtre général, la transposition, le sol, les pistes lancées à part, les pas bouclés, les notes
et les pads joués à la main.
« Garder l'impro », en haut à droite (Cmd + G), en fait un morceau pendant que ça continue de jouer. Le bouton dit combien de mesures
il a retenues. Clic droit : ne garder que les dernières minutes, ou reprendre un passage d'avant. Le menu Jouer propose la même chose
dans les autres vues.

Le morceau se range dans Mes morceaux > Impros, sous la date et l'heure du passage (Cmd + Maj + G ouvre le dernier). Ce n'est pas un
son mais un vrai projet : dans la vue Morceau, tes motifs s'enchaînent comme tu les as lancés, et chaque geste est un mouvement qui se
retouche. Une mesure dont tu as changé les notes en jouant devient un motif à part, rangé après les tiens.

Ce qu'il faut savoir :

- un passage va de la lecture à l'arrêt, et ses 256 dernières mesures sont gardées (huit minutes à 124 BPM). Braise se souvient des douze
  derniers passages, jusqu'à ce que tu quittes ;
- les notes jouées à la main se calent sur le pas le plus proche, sauf si « Garder mon rythme exact en enregistrant » est coché ;
- un morceau n'a qu'un tempo et qu'un swing : ceux qui ont duré le plus. La molette de hauteur d'un clavier MIDI n'est pas retenue ;
- ce qui se joue au hasard (chances, arpège au hasard) se rejoue au hasard. Les pads et les fondus prennent les sons qu'ils avaient à la
  fin du passage.

## La table de mixage

Le quatrième onglet, ou Cmd + K. Une tranche par piste : phaser, aigus, médiums, graves, côté, départs vers l'écho et la
réverbération, niveau avec sa crête, et une touche pour couper (clic droit : cette piste seule). À droite, le général,
avec la **Colle**, un compresseur à un seul bouton, et en rouge ce qu'il retient. Tout est neutre au départ, et le bouton
« Remettre à plat » y ramène. En vue Live, le panneau du bas a un onglet Mixage pour l'instrument affiché et le kick.

Clique sur une tranche : la suite de ses réglages s'affiche en bas, dans l'ordre où le son les traverse.

| Réglage | Ce qu'il fait |
| --- | --- |
| Coupe-bas | retire tout ce qui est plus grave ; à 20 Hz, rien |
| Saturation | épaissit, puis écrase, sans monter le volume |
| Graves à, Médiums à, Aigus à | où agissent les trois boutons d'égaliseur de la tranche |
| Finesse | plus fin, le bouton Médiums ne touche qu'une petite zone : de quoi enlever un son qui crie |
| Compression, Attaque, Retour | rapproche les sons faibles des forts, en laissant passer le coup ; en rouge, ce qui est retenu |
| Pompe | ce que le kick creuse dans cette piste ; pour les basses et les synthés, en plus ou en moins de la pompe générale |

L'égaliseur se règle aussi sur sa courbe : tire une poignée de côté pour la fréquence, vers le haut ou le bas pour la
force ; la molette change la finesse, un double-clic remet au repos. Un point à côté du nom signale une piste dont la suite
travaille. Tous ces boutons se bouclent en gestes et se dessinent dans un morceau, comme les autres.

### Les crêtes

À côté de chaque curseur, le vu-mètre garde un trait à la hauteur de la dernière crête, une seconde et demie. Le chiffre sous le curseur est la plus
forte depuis le départ, en dB ; il vire au rouge au-dessus de 0. Un clic dessus remet tous les chiffres à zéro, la lecture aussi. Le petit trait
gris marque 0 dB. La sortie générale a les siens dans la table et, dans toutes les vues, en haut à droite.

Une piste au-dessus de 0 ne sature pas toute seule : c'est la somme qui compte. Quand la sortie passe 0, Braise arrondit les crêtes au lieu
de les couper, et l'indicateur dit de combien elles dépassaient avant cet arrondi. Pour les garder entières, baisse le volume général.

## Le moteur du son

Chaque morceau garde le moteur avec lequel il a été fait. Un nouveau projet part avec l'affiné ; un morceau d'avant reste sur celui
d'origine, à l'échantillon près, tant qu'on ne choisit pas l'autre dans Morceau > Moteur du son. Le choix s'annule comme un réglage.

| Le moteur affiné | Ce qui change |
| --- | --- |
| Synthés, basses, charleys | moins de sons parasites dans les aigus ; le niveau et le caractère restent les mêmes |
| Réverb | seize lignes au lieu de huit, qui ondulent : elle est plus dense et ne sonne plus comme un tuyau. Un son placé à gauche y résonne plus à gauche (sauf les pads, dont le départ reste au centre) |
| Export avec finition | les crêtes arrivent entières et ne sont arrondies qu'une fois, au niveau final : le kick ressort davantage |

« Kick + », au-dessus de la batterie, ouvre la suite des boutons du kick, dans les deux moteurs : Plongeon et Chute (de combien et en
combien de temps la hauteur tombe), Clic, Tenue et Grain. Ils sont neutres au départ. Les batteries « Marteau » et « Abîme » s'en servent.

## Régler un pas à part

En vue Motif, Cmd + clic sur un pas le choisit (glisser pour en choisir plusieurs). La barre du haut règle alors sa
**chance** de jouer, le nombre de **coups** qui le découpent, son **décalage** et la longueur de **boucle** de la rangée. Les boutons de
l'instrument, eux, ne valent plus que pour ce pas : quatre réglages au plus par pas.

Le **+** à côté de la mesure 1 allonge le motif, jusqu'à quatre mesures. Dans un morceau, un motif de deux mesures se pose
donc sur deux mesures.

## Garder ses sons

Le menu au nom du son, sur chaque instrument, propose des sons tout faits et garde les tiens dans
`~/Library/Application Support/Braise/Instruments`. Un son de basse va à la première comme à la seconde.

## Jouer dans la vue Motif

| Geste | Effet |
| --- | --- |
| Espace | lecture ou arrêt |
| 1 à 8 | choisir un motif (en lecture, le changement se fait sur la barre) ; 9 et 0 pour les huit d'avant ou d'après |
| Clic sur un pas | poser ou enlever ; glisser pour peindre |
| Maj + clic, ou clic droit | accent |
| Bouton rotatif | glisser vers le haut ou le bas ; Maj pour affiner ; double-clic pour revenir au départ |
| Q S D F G H J K L M | notes blanches au clavier AZERTY ; Z E, T Y U, O P pour les dièses |
| W, X | octave en dessous, au-dessus |
| Tab | le clavier joue la basse, le synthé ou les pads |
| R, ou Cmd + R | enregistrer ce que tu joues |
| Cmd + Z | annuler |

Les onglets Basse 1 et Basse 2, Synthé 1 et Synthé 2, donnent quatre instruments indépendants : chacun a ses notes, ses
réglages et sa piste. Un point sur un onglet caché signale qu'il joue dans le motif. Sur les synthés, **Mouvement** montre
le reste des réglages : forme et calage de l'ondulation, arpège, fondu.

## Jouer sur les pads

L'onglet **Pads**, à côté de Batterie, ouvre un carré de seize pads. Le premier est en bas à gauche, comme sur une MPC.
Au clavier (Tab jusqu'aux pads), seize touches forment le même carré : `1234`, `AZER`, `QSDF`, `WXCV`.

| Jeu | Ce qu'il joue |
| --- | --- |
| Sons de Braise | une batterie, une note de basse, une note ou un accord de synthé, au choix pour chaque pad |
| Mes sons | tes fichiers audio (WAV, AIFF, MP3, M4A, AAC, FLAC, CAF), 30 secondes au plus par pad |

| Geste | Effet |
| --- | --- |
| Clic sur un pad, ou sa touche | le jouer et le choisir ; Maj pour accentuer |
| Déposer des fichiers ou un dossier sur un pad, ou Cmd + I | importer ; les sons suivants vont sur les pads vides |
| Tirer les bords de la forme d'onde | ne garder qu'une partie du son ; double-clic pour tout reprendre |
| Lecture : Coup, Tenu, Boucle | jouer le son en entier, tant que le pad est enfoncé, ou en boucle |
| Groupe | les pads d'un même groupe se coupent entre eux |
| Découper | en 4, 8 ou 16 parts égales, ou à chaque attaque : un morceau par pad libre, posés aussitôt dans le motif si la case du menu est cochée |
| Retourner | jouer le son à l'envers ; une seconde fois le remet à l'endroit |
| Caler au tempo | faire durer une boucle un nombre rond de temps : en l'étirant, sa hauteur ne change pas ; « comme un disque », elle change aussi |
| Répéter | en lecture, un pad tenu rejoue tout seul à la noire, à la croche ou à la double croche |

**Enregistrer en direct** : en vue Motif, le bouton rouge puis Espace. Ce que tu joues sur les pads ou au clavier se cale sur
le pas le plus proche et s'ajoute au motif ; Cmd + Z enlève un passage à la fois. Le métronome, à côté, ne s'exporte pas.

Une sortie sans fil retarde souvent le son d'un quart de seconde : pour jouer en direct, prends les haut-parleurs du Mac ou un
casque filaire (menu Audio). Braise tient compte de ce retard quand elle enregistre.

Les sons importés sont copiés dans `~/Library/Application Support/Braise/Sons`, et un projet enregistré les emporte avec lui.

### Reprendre ce qui vient de jouer

Braise garde toujours les trente dernières secondes de ce qu'elle joue. Quand un passage te plaît, tu le mets sur un pad après coup, sans
arrêter la lecture : Cmd + P, l'onglet **Reprendre** en bas de la vue Live, ou le bouton « Reprendre... » des pads en vue Motif.

- **1, 2, 4 ou 8** : autant de mesures entières, coupées à l'échantillon près. Une touche s'éclaire dès qu'il y en a assez ; huit mesures
  ne tiennent sur un pad qu'à partir de 64 BPM.
- **La source** : tout ce qu'on entend, la batterie, une seule ligne, ou les pads. « Tout » emporte les échos et les effets de scène. Une ligne
  seule se reprend sans son écho ni sa réverb, que le pad refait avec les mêmes réglages.
- **Enregistrer** : d'une barre à l'autre pendant la lecture, un appui pour commencer et un pour finir. Un appui un peu en retard compte pour
  la barre qui vient de passer. À l'arrêt, l'enregistrement est libre, et ses silences sont coupés.

Le son va sur le pad choisi s'il est vide, sinon sur le premier libre, au niveau où il s'entendait. Il n'efface jamais un autre son, et Cmd + Z
l'enlève. Ces touches s'associent à un contrôleur MIDI.

Une boucle reprise ici sait combien de temps elle dure : après un changement de tempo, « Caler au tempo » la remet d'aplomb sans hésiter. On
peut l'étirer autant de fois qu'on veut, Braise repart toujours de l'original. Plus tu t'éloignes du tempo d'origine, plus les sons tenus
commencent à s'en ressentir. Le bouton Accord se combine avec l'étirement : règle-le d'abord, puis cale la boucle, et elle change de
hauteur sans changer de durée.

**L'entrée.** La source « Entrée » écoute le micro ou la prise ligne : une voix, une guitare, une autre machine. L'appareil se choisit dans Audio >
Entrée des prises. macOS demande ton accord la première fois. Braise n'écoute que tant qu'« Entrée » est allumé, rien ne quitte le Mac, et seul
ce que tu mets sur un pad est gardé. Ce que tu joues est recalé sur ce que tu entendais. Quelques conseils :

- prends un casque, sinon le micro reprend aussi les haut-parleurs ;
- évite le micro d'un casque sans fil : dès qu'il écoute, le son du casque se dégrade ;
- on ne s'entend pas à travers Braise : seul le niveau s'affiche ;
- si le niveau reste à zéro, regarde Réglages Système > Confidentialité et sécurité > Micro. macOS peut redemander après une mise à jour de
  Braise.

## Épaissir le synthé

À droite de chaque synthé : **Voix** (Mono ou Poly), **Stéréo** et **Chorus**. À zéro et en Mono, le son est celui
d'avant.

| Geste, avec les voix en Poly | Effet |
| --- | --- |
| Clic dans la grille | ajouter une note à ce pas, ou l'enlever ; quatre au plus |
| Clic droit | poser un accord tout fait : mineur, majeur, septième, neuvième, sus, quinte |
| Glisser une note, ou Maj + glisser | la déplacer, ou déplacer tout l'accord |
| Glisser sur la rangée Lié | prolonger l'accord ; les notes communes avec le suivant restent tenues |
| Plusieurs touches du clavier | jouer un accord à la main |

En Mono, un pas ne joue que sa note la plus grave, et une liaison fait glisser vers la suivante. Le bouton Voix peut
changer en cours de morceau : le même synthé passe ainsi de la nappe à la mélodie.

## Changer de machine

Au-dessus des oscillateurs de chaque synthé, dans les deux vues : ce qui fabrique le son avant le filtre. « Braise » garde les deux
oscillateurs ; les cinq autres sont des machines imaginaires, avec cinq boutons chacune. Le filtre, les contours, Sub, Bruit, Brasier et
les effets restent les mêmes. Changer de machine pendant une note se fait sans claquement.

| Machine | Ce que c'est | Ses boutons |
| --- | --- | --- |
| Givre | des ondes pures qui se secouent : métallique et froid | Rapport, Gel, Éclat, Cristal, Fêlure |
| Gorge | des cordes vocales et une bouche : des voix graves, sans paroles | Voyelle, Taille, Râle, Souffle, Foule |
| Essaim | neuf ondes qui volent ensemble : nappes sombres et bourdons | Nuée, Nombre, Agitation, Profondeur, Voile |
| Marée | une onde qui se change en une autre, parmi douze | Position, Courant, Pli, Remous, Abysse |
| Ferraille | ce qui sonne quand on le frappe ou qu'on le frotte : cordes, barres, cloches, tôles | Matière, Résonance, Dureté, Endroit, Frottement |

Le menu des sons les range par machine ; dix-huit sont fournis. Le dernier bouton de l'ondulation, « Largeur » sur les oscillateurs, agit
sur le bouton le plus parlant de la machine et prend son nom.

**Modulations** ouvre quatre lignes « ceci fait bouger cela ». Ce qui bouge : la hauteur, la coupure, la réso, le brasier, le sub, le
bruit, le volume, la place entre gauche et droite, et les cinq boutons de la machine. Ce qui fait bouger : les contours, les ondulations,
l'accent, la note jouée, un hasard par note, une dérive lente. La fenêtre ajoute de quoi bouger en plus : une seconde ondulation et un
troisième contour. Une force négative tire dans l'autre sens.

## Brancher des appareils MIDI

Branche un clavier, un contrôleur, un synthé ou une boîte à rythmes : Braise le reconnaît aussitôt, et une prise MIDI
apparaît en haut de la fenêtre. Un clic dessus (ou Cmd + Maj + M) ouvre la liste des appareils ; chacun y montre ce qu'il
vient de faire, de quoi vérifier un branchement.

**Jouer.** Les touches jouent l'instrument affiché, une octave plus bas pour une basse ; les pads (canal 10) jouent les
seize pads. Un appareil peut aussi garder toujours le même instrument, ou en jouer un par canal : 1 Basse 1, 2 Synthé 1,
3 Basse 2, 4 Synthé 2, 10 la batterie, 11 les pads, sans changer d'octave. Tout s'enregistre dans le motif quand le bouton
rouge est allumé. La molette de hauteur dévie la ligne d'un ton, la pédale tient les notes, et une touche frappée fort joue
un accent : Braise ne connaît que deux forces, comme ses motifs.

**Régler.** Cmd + Maj + A montre tout ce qui peut s'associer : clique sur un bouton de l'écran, tourne celui du contrôleur,
et recommence ; Échap pour finir. Un bouton choisi en vue Live suit l'instrument affiché, un bouton choisi ailleurs garde son
réglage. Les touches et les pads peuvent lancer la lecture, un motif, un effet de scène, une coupure, une reprise. Un bouton physique ne prend la
main qu'en passant par la position affichée, le son ne saute donc jamais. Sans rien associer, la molette de modulation
mène au second son de l'instrument (ou ouvre son filtre), les boutons 74 et 71 règlent le filtre et la résonance, et
quelques autres suivent la norme (7 niveau, 10 côté, 72, 73 et 75 le volume, 91 réverbération, 93 chorus, 94 écho).

**Jouer des machines.** Chaque piste peut jouer une machine, sur le canal de ton choix. La batterie envoie les notes
qu'attendent les TR de Roland et presque toutes les autres : kick 36, caisse claire 38, clap 39, charleys 42 et 46, tom 45,
rim 37, cloche 56. Pour n'entendre que la machine, baisse le niveau de la piste ; la couper fait taire les deux.

**L'horloge.** Braise peut donner le tempo, le départ et l'arrêt aux machines, ou suivre ceux d'une autre. Quand elle
suit, seul le premier coup arrive avec le retard de la carte son ; dès le deuxième temps, tout tombe ensemble.

Ces réglages valent pour tous les projets ; ils sont dans `~/Library/Application Support/Braise/midi.json`.

Si le MIDI tombe, au lancement ou en jouant, Braise relâche les notes qu'il tenait et le relance toute seule. Au bout de cinq essais ratés,
un bouton Réessayer apparaît dans MIDI > Appareils MIDI. Une boîte à rythmes calée sur l'horloge de Braise perd sa place pendant la coupure :
arrête et relance la lecture pour la recaler.

## Faire un morceau

Passe de Motif à Morceau en haut de la fenêtre (Cmd + L). Pour voir un exemple :
Fichier > Charger « Premières braises ». Il ne s'abîme pas : l'enregistrer demande un nom.

### Mes morceaux

Fichier > Mes morceaux montre les projets rangés dans ton dossier, `~/Music/Braise/Projets` au départ, et ceux de ses sous-dossiers.
Il est relu à chaque ouverture : un fichier `.braise` posé là apparaît aussitôt, sans rien fabriquer. Un nouveau projet s'y enregistre
par défaut. « Choisir le dossier de mes morceaux... », tout en bas, en prend un autre ; rien n'est déplacé, les projets de l'ancien y
restent. Ici tu ouvres le vrai fichier : Cmd + S le met à jour.

| Geste | Effet |
| --- | --- |
| Clic ou glisser sur la rangée Motifs | poser le motif choisi ; au-delà de la fin, le morceau s'allonge |
| Clic droit sur un motif | le prendre pour le poser ailleurs |
| Clic ou glisser sur une piste | la couper ou la rétablir à ces mesures |
| Clic sur la règle | partir de cette mesure ; en lecture, y sauter à la barre suivante |
| ◀◀ et ▶▶, ou les flèches gauche et droite | reculer ou avancer de quatre mesures sans casser le rythme ; en tenant, le morceau défile, de plus en plus vite |
| Glisser sur la règle | sélectionner des mesures : Cmd + C, Cmd + V, Cmd + D (dupliquer), Effacer |
| Tirer la fin du morceau, sur la règle | l'allonger ou le raccourcir |
| R | enregistrer tes gestes sur les boutons pendant la lecture |
| Clic dans la courbe du bas | poser un point ; glisser pour le déplacer, clic droit pour l'enlever |
| B, Retour | boucle (sur la sélection s'il y en a une), revenir au début |
| Cmd + molette, ou pincer | agrandir la vue |

Un point sous un bouton indique que le morceau le fait bouger. Si tu le tournes pendant la lecture sans enregistrer,
il reste à toi jusqu'à l'arrêt. Le tempo et le swing ne bougent pas pendant un morceau, long de 256 mesures au plus.

Le travail en cours est gardé dans `~/Library/Application Support/Braise` et revient au lancement suivant.
Fichier > Exporter produit un WAV en 48 kHz, 24 bits : quatre mesures du motif, ou le morceau entier.

### La finition

Un morceau entier reçoit une finition à l'export, choisie dans Fichier > Finition du morceau. Braise mesure le niveau
perçu (en LUFS), règle le volume, retient les crêtes, même celles qui tombent entre deux échantillons, et dit si le son
tient en mono, comme sur beaucoup de sonos de club.

| Finition | Niveau perçu | Crête au plus | Pour |
| --- | --- | --- | --- |
| SoundCloud | −14 LUFS | −1 dB | l'envoi en ligne : tout le relief est gardé |
| Club | −9 LUFS | −1 dB | jouer le fichier entre deux titres du commerce |
| Telle quelle | celui de Braise | sans limite | finir le son ailleurs |

Le limiteur ne retient jamais plus de 6 dB : un morceau trop sec pour monter jusqu'à la cible s'arrête avant, et Braise le
dit. La finition ne change ni le morceau ni ce que tu entends dans Braise. Un motif sort toujours tel quel.

Avec le moteur affiné, les crêtes arrivent entières : la finition peut alors en retenir jusqu'à 10 dB, l'arrondi que l'autre moteur
fait en jouant compris.

### Comparer à un titre de référence

Fichier > Comparer à un titre de référence... met ton morceau face à un fichier audio que tu as choisi. Les deux sont ramenés au même
volume, et seuls les passages où presque tout joue sont lus. Braise dessine leurs deux courbes, des graves aux aigus, puis dit ce qui
les sépare : l'équilibre, le relief, la largeur et le volume. Rien n'est gardé du titre de référence.

### L'export en pistes, pour FL Studio ou un autre logiciel

Fichier > Exporter le morceau en pistes séparées... crée un dossier neuf là où tu le demandes :

- un WAV par instrument, tous de la même longueur et calés au début. Le numéro d'un instrument ne change jamais ; une piste
  muette n'a pas de fichier, et les 16 pads sortent ensemble, comme sur la table de mixage ;
- l'écho et la réverb dans deux fichiers à part, pour pouvoir les remplacer ;
- `Notes.mid`, les notes telles qu'elles ont été jouées, un canal par instrument ;
- `00 Mix complet.wav`, le morceau tel que Braise le joue, sans finition, pour comparer ;
- `LISEZ-MOI.txt`, le tempo à régler et la marche à suivre.

Les effets de la table et les mouvements de boutons sont dans les pistes. Colle, Chaleur et l'arrondi des crêtes agissent sur
le morceau entier, comme les effets de scène d'une impro gardée : ils n'y sont pas, et la somme des pistes diffère donc du mix. Les WAV sont en 32 bits à virgule,
où aucune crête n'est coupée. Compte 2 Go pour un morceau de cinq minutes. En vue Motif, c'est le motif affiché qui sort.

### Publier sur SoundCloud

Fichier > Publier sur SoundCloud (Cmd + Maj + E) prépare l'envoi du morceau entier. Remplis la fiche (titre, artiste, genre, tags,
description, pochette) et choisis la finition, SoundCloud au départ : Braise calcule le son en FLAC (identique au WAV au bit près, un tiers de moins), range tout dans `~/Music/Braise/<titre>` et ouvre la page d'envoi. Il reste à glisser
le fichier dans la page et à coller les textes, chacun avec son bouton Copier. La fenêtre reste par-dessus le navigateur en attendant.

Braise n'envoie rien elle-même et ne connaît pas ton compte : SoundCloud réserve l'envoi par un programme aux abonnés Artist Pro.
La première fiche propose une pochette toute faite. L'artiste, le genre, la pochette et le dossier reviennent pour le morceau suivant ; la fiche de chaque morceau est gardée.

## Changer de langue

Braise parle français, anglais et allemand. Au premier lancement, elle prend la langue de l'ordinateur ; ensuite, le menu Langue en change,
et la fenêtre se refait aussitôt, au même endroit, avec le même projet. Les projets sont les mêmes dans toutes les langues.
Les touches affichées sont celles du clavier branché, pas celles de la langue.

Pour ajouter une langue, ou corriger une traduction : menu Langue, « Ajouter ou corriger une traduction... ». Le dossier « Langues » s'ouvre
avec un modèle, `modele.json`, et son mode d'emploi. Copie le modèle sous le code de la langue (`es.json`, `it.json`...) et écris les
traductions à droite des textes français : la langue apparaît dans le menu. Ce qui n'est pas traduit reste en français. Un fichier `en.json` ou
`de.json` posé là corrige l'anglais ou l'allemand fournis, texte par texte. Choisir à nouveau la langue affichée relit son fichier.

Restent en français : le titre de la démo, l'installateur Windows et l'essai qu'il lance à la fin.

## Le code

| Fichier | Rôle |
| --- | --- |
| `braise/params.py` | la liste des réglages et des motifs |
| `braise/dsp.py` | les oscillateurs, filtres, batteries, effets et le séquenceur (compilés par Numba) |
| `braise/machines.py`, `braise/bricks.py` | les cinq machines imaginaires ; les briques qu'elles partagent avec les autres instruments |
| `braise/engine.py` | le processus audio, séparé de l'interface, et l'export |
| `braise/compiled.py` | où est rangé le moteur compilé, et quand il faut le refaire |
| `braise/crests.py` | les crêtes que montrent les vu-mètres |
| `braise/compare.py` | le portrait d'un son, et ce qui sépare un morceau d'une référence |
| `braise/stems.py` | l'export en pistes séparées, WAV et MIDI |
| `braise/midi.py` | le processus MIDI : claviers, machines, horloge donnée ou suivie |
| `braise/song.py` | le morceau : suite de motifs, coupures, mouvements des boutons |
| `braise/diary.py`, `braise/impro.py` | la mémoire du jeu, d'après le journal du moteur ; en faire un morceau |
| `braise/pads.py` | les deux jeux de pads, l'import et la bibliothèque des sons |
| `braise/tape.py`, `braise/ear.py` | la bande : ce qui vient de jouer et ce qui entre ; le micro ou la prise ligne |
| `braise/loops.py`, `braise/stretch.py` | la durée d'une boucle et ses morceaux ; l'étirer sans changer sa hauteur, trouver ses attaques |
| `braise/sounds.py`, `braise/factory.py` | garder, retrouver et jeter un son ; les sons fournis |
| `braise/duet.py` | ce que répond le partenaire, mesure par mesure |
| `braise/scales.py` | les gammes de la grille Live, et une note quand le sol change |
| `braise/project.py` | les fichiers `.braise`, la démo, le remplissage au hasard |
| `braise/shelf.py` | « Mes morceaux » : le dossier des projets, et ce qui s'y trouve |
| `braise/files.py` | lire et écrire un fichier sans jamais perdre celui d'avant |
| `braise/words.py`, `braise/langues/` | les langues : le français est dans le code, les autres dans un fichier chacune |
| `braise/publish.py` | la fiche d'un morceau à publier et son dossier ; la fenêtre est dans `ui/publish_view.py` |
| `braise/finish.py`, `braise/loud.py` | la finition d'un export ; la mesure du niveau perçu, des crêtes réelles, et le limiteur |
| `braise/places.py` | ce qui change entre Mac et Windows ; le reste est dans `media.py` (import de sons), `ui/keys.py` et `ui/windows.py` |
| `braise/check.py` | l'essai de chaque partie, que l'installateur Windows lance à la fin |
| `braise/ui/` | la fenêtre (Qt), détaillée juste après |
| `demos/` | le morceau fourni et le script qui l'écrit ; `atelier.py` est l'outillage pour en composer d'autres. Un script ne touche pas à un titre déjà écrit, sauf avec `--remplacer` |

Dans `braise/ui/` :

| Fichiers | Rôle |
| --- | --- |
| `app.py`, `main.py`, `project_window.py` | le démarrage ; la fenêtre et ses vues ; ouvrir, enregistrer et exporter |
| `state.py`, `pattern_model.py`, `sound_model.py`, `model.py`, `recorder.py` | ce que la fenêtre montre et modifie : le projet et l'annulation, puis les motifs, les sons, les pads et le morceau, l'enregistrement |
| `keyboard.py`, `keymap.py`, `keys.py`, `trackpad.py` | jouer au clavier du Mac ou du PC, et la pression du doigt |
| `menus.py`, `guide.py` | les menus, et les textes d'aide |
| `live_page.py`, `live_grid.py`, `live_view.py`, `sculpt_view.py`, `impro_view.py` | la vue Live ; garder l'impro |
| `ground.py`, `ground_board.py` | le sol qui bouge et sa boucle ; ses huit touches |
| `partner.py`, `partner_board.py` | le partenaire : ce qu'il écoute, et le brouillon où il écrit ; son tableau |
| `launch.py`, `launch_board.py` | les pistes lancées séparément ; leur tableau |
| `sampling.py`, `take_board.py` | reprendre, enregistrer, découper, retourner et étirer un son ; le tableau des prises |
| `instruments.py`, `pads_panel.py`, `grids.py`, `steps_view.py`, `pads_view.py` | la vue Motif |
| `song_panel.py`, `song_view.py` ; `mixer_view.py` | la vue Morceau ; la vue Mix |
| `canvas.py`, `knobs.py`, `buttons.py`, `panels.py`, `dialogs.py`, `theme.py` | les briques : ce qui se dessine à la main, boutons, cadres, questions, couleurs |
| `machine_view.py`, `kick_view.py`, `sounds_view.py` | les machines, modulations et macros ; la suite du kick ; la liste des sons |
| `midi_desk.py`, `midi_view.py` | les appareils MIDI et leurs associations ; leur fenêtre |
| `publish_view.py`, `compare_view.py` | publier ; comparer à une référence |
| `windows.py` | ce qui est propre à Windows |

    uv run pytest            # les tests
    uv run python scripts/verify.py                         # toute la relecture (voir plus bas), en une minute
    bash scripts/build_app.sh     # reconstruit dist/Braise.app
    uv run --with pefile python scripts/build_windows.py    # reconstruit dist/Braise-Windows.zip, depuis le Mac
    uv run --with av pytest tests/test_media.py             # l'import de sons de Windows, comparé à celui du Mac
    uv run python -m braise.check                           # essaie chaque partie de Braise sur cet ordinateur

## Relire le code

`uv run python scripts/verify.py` refait toute la relecture. Il dit « Tout va bien » et rend 0, ou montre ce qui ne va
pas. Les règles sont dans `pyproject.toml`.

| Ce qui est vérifié | Avec quoi | D'après |
| --- | --- | --- |
| l'écriture, les noms, les descriptions, la complexité, les pièges connus | ruff | [PEP 8](https://peps.python.org/pep-0008/), [PEP 257](https://peps.python.org/pep-0257/) |
| aucune fonction de plus de 60 lignes, aucun fichier de plus de 900 | `scripts/longueurs.py` | |
| les types, écrits partout | mypy | [PEP 484](https://peps.python.org/pep-0484/) |
| la sécurité | bandit, et les règles « S » de ruff | [guide OpenSSF pour Python](https://best.openssf.org/Secure-Coding-Guide-for-Python/) |
| les failles connues des bibliothèques | uv audit, sauté sans réseau | |
| le code qui ne sert plus | vulture | |
| le comportement | pytest, un processus par fichier | |
| le son, avec `--tout` | l'empreinte du morceau fourni, gardée dans `tests/titres.json` | |

`--tout` rend chaque morceau et compare le résultat au bit près. L'empreinte a été faite sur un Mac Apple silicon : un autre
processeur peut arrondir autrement, et `--retenir` la refait alors chez toi. Après un changement de son voulu, `--retenir` les met à jour.

Les fichiers du moteur (`dsp.py`, `bricks.py`, `machines.py`, `loud.py`) échappent à mypy et aux mesures de
complexité et de longueur : Numba vérifie leurs types en les compilant, et découper leurs boucles changerait l'ordre des calculs, donc
le son.

Pour relire un changement à la main, l'ordre du [guide de Google](https://google.github.io/eng-practices/review/reviewer/looking-for.html)
convient bien : la conception, puis ce que ça fait, la complexité, les tests, les noms, les commentaires.

Les risques, les limites de taille et la marche à suivre quand une faille est trouvée sont dans [SECURITY.md](../SECURITY.md).
