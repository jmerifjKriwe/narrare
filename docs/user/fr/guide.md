# Guide d’utilisation de Narrare

Narrare est un environnement d’écriture local d’abord pour romans. Il tourne
sur ta propre machine, garde le manuscrit et la base de connaissances dans ton
propre PostgreSQL, et n’a besoin d’aucun compte. Le modèle est facultatif pour
un premier aperçu et configurable quand tu veux une vraie prose.

Ce guide couvre l’application telle qu’elle existe aujourd’hui : la
configuration au premier lancement, la bibliothèque, l’espace d’écriture, la
continuation, le mode zen, les fournisseurs et les autres surfaces. Ce n’est
pas l’inventaire généré des écrans ; c’est
[l’index des capacités](../INDEX.md). L’installation, la mise à jour et la
restauration sont dans [Installer Narrare](install.md). Quand un message te
bloque, la [page de dépannage](troubleshooting.md) nomme les causes et les
correctifs, et le [glossaire](glossary.md) explique le vocabulaire utilisé ici
et dans l’interface.

## Commencer ici

Il te faut une instance Narrare en marche et un navigateur. La
[page d’installation](install.md) couvre l’image de conteneur, la base de
données avec `pgvector` et le premier démarrage. Une fois qu’elle tourne,
ouvre l’adresse qu’elle sert (`http://localhost:8000` pour l’installation
Compose) et l’application est prête.

Il y a un utilisateur local, une base de données et une machine. Narrare n’a
ni connexion, ni compte hébergé, ni télémétrie. La seule fonction qui envoie
le contenu de ton histoire hors de la machine est un fournisseur de modèles
configuré ; avec un point de terminaison local, la prose reste là où elle est.

Une instance neuve arrive sur l’écran d’accueil. Tu n’as pas à configurer un
modèle d’abord : l’étape de connexion de l’assistant de configuration peut en
connecter un, et sa voie « Continuer sans IA » met en place Narrare sans
modèle — chaque action d’IA signale alors que l’IA est désactivée et renvoie
à **Paramètres → Règles d’IA**. Connecte-y un vrai fournisseur quand tu veux
que le modèle écrive avec toi ; c’est décrit sous
[Fournisseurs, modèles et profils de sortie](#fournisseurs-modèles-et-profils-de-sortie).

Certains contrôles sont visibles mais désactivés et portent une mention
« Pas encore disponible ». Ce guide les laisse de côté et ne les présente
jamais comme fonctionnels.

## Premier lancement, l’assistant de configuration

![L’accueil au premier lancement : commencer une nouvelle œuvre ou choisir une démo](../../../assets/screenshots/24-welcome-setup.png)

L’écran d’accueil offre trois voies d’entrée :

- **Ouvrir une nouvelle œuvre** lance la configuration en cinq étapes : la base
  du projet, la structure dramatique, les règles du partenaire IA, la
  connexion, et la mise à disposition. Elle prend quelques minutes et se
  termine par un livre sur l’étagère.
- **Explorer un monde choisi** ouvre le même assistant avec l’un des trois
  romans de démonstration présélectionnés. Une démo arrive avec ses chapitres
  et ses personnages déjà en place.
- **Apporter un manuscrit existant** est désactivé dans cette version et le
  dit. Il n’y a pas encore de surface d’importation de manuscrit.

Les étapes de l’assistant :

1. **Base du projet et modèle.** Choisis une toile vierge ou l’un des modèles
   proposés. Sur la voie vierge, tu saisis un titre de travail, une ou
   plusieurs étiquettes de genre et une longueur cible ; l’aperçu de la
   couverture suit le titre au fur et à mesure que tu tapes. Sur la voie d’un
   modèle, le titre et le genre viennent du modèle et s’affichent comme des
   champs liés.

   ![L’étape de base : un titre de travail, deux genres et l’aperçu de couverture en direct](../../../assets/screenshots/45-setup-basis.png)

2. **Structure.** Choisis l’une des cinq formes dramatiques : l’arc classique
   en trois actes, le Voyage du héros, la grille de beats Save the Cat, la
   structure en cinq actes ou la structure narrative en sept points. Choisis
   aussi une typologie d’auteur — l’Explorateur (Pantser), l’Hybride
   (Plantser) ou l’Architecte (Plotter) — qui fixe la posture que
   l’assistant doit prendre. L’étape prévisualise la courbe de tension et la
   longueur cible.
3. **Partenaire IA et règles de causalité.** Choisis le rôle de l’assistant
   (archiviste silencieux et vérificateur de faits, co-auteur atmosphérique,
   lecteur socratique ou partenaire de sparring expérimental) et une rigueur
   du canon de 1 (libre) à 5 (tolérance zéro). Ce sont des réglages par défaut
   du projet ; les mêmes réponses sont modifiables plus tard dans les valeurs
   par défaut de l’atelier sous **Paramètres** et, livre par livre, dans les
   réglages du livre.
4. **Connexion.** Cette étape demande quels modèles Narrare utilise. La moitié
   **Modèle de langage** prend un préréglage — son URL de base arrive
   préremplie — ou ta propre saisie de point de terminaison (« Personnalisé »)
   avec URL de base, clé API et identifiant du modèle ; **Tester la connexion**
   interroge le point de terminaison et signale la latence ou l’échec. La
   moitié **Embedding** alimente la recherche de sources : choisis une entrée
   du catalogue et télécharge-la — l’entrée Gemma se déverrouille dès que tu
   acceptes ses conditions de licence — ou bascule la moitié sur ton propre
   point de terminaison. Le garde-fou de l’étape est honnête : **Continuer
   vers l’étape 5 — provisionnement & démarrage** ne se déverrouille que
   lorsque les deux tests sont au vert. La voie explicite pour passer outre
   est le lien **Continuer sans IA**. Il ouvre une confirmation (« Continuer
   sans IA ? ») qui nomme ce qui reste désactivé — la continuation,
   l’extraction, le contrôle de cohérence, l’entretien et la recherche de
   sources — et son **Continuer** confirmé met en place l’instance sans IA.
   Rien ne se perd ainsi : l’IA peut être réactivée à tout moment sous
   **Paramètres → Règles d’IA**.
5. **Mise à disposition et démarrage.** C’est la seule étape qui écrit. Elle
   crée l’utilisateur, le roman et, pour un modèle, ses chapitres — en gardant
   la connexion que l’étape précédente a vérifiée, ou, sur la voie sans IA, la
   réponse que l’instance continue sans IA. Si l’écriture est refusée, les
   réponses restent en place et **Réessayer** la répète. Quand elle réussit,
   la page propose l’espace d’écriture ou le graphe de lore.

Un manuscrit vierge commence sans chapitre ; crée le premier chapitre dans
l’espace d’écriture. Un modèle commence avec sa structure de chapitres et ses
personnages. La configuration ne se fait qu’une fois par instance : une
instance déjà configurée va directement à la bibliothèque.

## La bibliothèque

![Trois romans dont le plus récemment modifié est proposé pour reprendre l’écriture](../../../assets/screenshots/37-shelf.png)

La bibliothèque est la surface d’accueil. Le héros **En cours d’écriture**
est le livre actif le plus récemment modifié ; **Continuer l’écriture** ouvre
sa dernière scène modifiée et nomme le chapitre et la scène où la reprise se
fera. La grille contient les autres livres avec leur couverture, leur
progression, leur nombre de mots, leur nombre de chapitres, leur statut et
leur dernière modification.

Sur l’étagère, tu peux :

- chercher par titre, genre ou personnage, et filtrer par genre, statut ou
  archive ;
- ouvrir les options d’un livre pour le dupliquer ou le mettre aux archives
  (et le restaurer depuis là) ; l’archivage est réversible et demande d’abord
  une confirmation ;
- créer un nouveau livre avec **Créer un livre**. Le dialogue demande un
  titre de travail, des étiquettes de genre et une longueur cible,
  prévisualise la couverture, et hérite de la typologie d’auteur, de la
  dramaturgie, du rôle de l’IA et de la rigueur du canon depuis les réglages
  de l’atelier. Un refus garde les réponses à l’écran.

La bannière d’activité vaut pour tout l’atelier, pas livre par livre : elle
montre l’objectif quotidien et les mots nets du jour sur tous les romans, la
moyenne hebdomadaire, et une courbe des trente derniers jours dont le point
marqué est aujourd’hui (la limite de jour est en UTC). Un jour sans écriture
est signalé comme tel, et un jour qui a retiré plus de mots qu’il n’en a
ajouté est signalé honnêtement. L’objectif quotidien lui-même se règle sous
**Paramètres**, pas sur l’étagère.

## L’espace d’écriture

![L’espace d’écriture centré sur la scène, avec l’explorateur, l’éditeur et les panneaux réunis](../../../assets/screenshots/20-workspace-rebuilt.png)

Narrare traite un roman comme des chapitres et des scènes, pas comme un seul
long fichier. L’espace d’écriture a trois colonnes :

- l’**Explorateur de manuscrit** à gauche : l’identité du livre, l’objectif
  quotidien, l’arbre des scènes, et une petite carte de l’étagère ;
- l’**Éditeur** au milieu : la prose d’une scène à la fois ;
- l’**Inspecteur** à droite : le vérificateur de cohérence, le panneau de
  savoir et les métadonnées du livre.

Sélectionner une scène dans l’arbre l’ouvre. À l’arrivée, l’espace d’écriture
sélectionne la dernière scène modifiée. **Nouveau chapitre** crée un chapitre
vide ; **Nouvelle scène** ajoute une scène sous le chapitre actif. Les menus
de chapitre et de scène renomment, modifient ou suppriment ; supprimer un
chapitre supprime aussi ses scènes après une confirmation nommée. Les réglages
d’une scène peuvent porter un titre, un lieu et un temps de l’histoire.
L’arbre peut être réordonné en tirant la poignée d’une ligne, ou avec les
touches fléchées pendant que la poignée a le focus.

L’**enregistrement automatique** tourne après chaque pause (le délai
anti-rebond est de 800 ms). Le pied de l’éditeur signale **Enregistrement …**,
**Enregistré automatiquement**, ou **Échec de l’enregistrement automatique** ;
l’indicateur d’enregistrement de la coquille utilise les formes plus courtes
**Enregistrement …**, **Enregistré**, ou **Échec de l’enregistrement**. Un
enregistrement échoué garde les mots dans l’éditeur : réessaie, et ils sont
renvoyés. Un enregistrement échoué protège aussi un changement de scène ou
de route — **Rester** te garde sur place, **Abandonner et quitter** abandonne
le brouillon non enregistré. L’invite de déchargement du navigateur couvre la
fermeture d’un onglet.

L’emphase fonctionne de deux façons — sélectionne des mots et appuie sur
**Gras** ou **Italique** (ou `Ctrl+B` / `Ctrl+I`, `Cmd` sur macOS), ou tape
`*mot*` / `**mot**` et la paire se convertit au fil de la frappe. Un seul `*`
dans une phrase est du texte ordinaire ; un astérisque littéral s’écrit `\*` ;
sinon, il s’apparierait. `---` seul sur une ligne fait le séparateur
maison ; un `***` tapé s’y joint dès qu’un espace le suit, et les lignes
`***` et `* * *` collées ou importées sont aussi des séparateurs. Les
astérisques tapés dans une phrase restent des lettres. Les marques survivent
à l’enregistrement automatique, au rechargement et à l’export inchangées.

La carte d’identité ouvre les **Réglages du livre**, où le titre, l’auteur,
le genre, la langue du manuscrit, la quatrième de couverture, le statut, la
longueur cible, la série et le tome, la forme dramatique, la typologie, le
rôle de l’IA et la rigueur du canon peuvent être modifiés. L’objectif
quotidien et la cible de chaque chapitre se règlent depuis leurs propres
petits dialogues. Les nombres de mots et la progression se lisent dans les
scènes elles-mêmes.

## Continuation et texte fantôme

![Un chapitre ouvert dans l’éditeur de scène et une continuation grise proposée sous la prose, avec sa pastille d’acceptation Tab](../../../assets/screenshots/35-workspace-continuation.png)

**Poursuivre l’écriture** demande au modèle configuré de continuer la scène
enregistrée. La réponse se déverse en fantôme gris sous la prose. Le fantôme
est provisoire : il ne fait pas partie du manuscrit tant que tu ne l’acceptes
pas.

- **Tab** accepte la suggestion et l’insère dans la scène.
- **Échap** l’écarte.
- Taper dans l’éditeur le fait disparaître.
- Changer de scène le retire ; un fantôme appartient à la fin de scène pour
  laquelle on l’a demandé.
- Pendant que le flux tourne, **Arrêter** y met fin. Un flux interrompu ne
  laisse jamais une demi-phrase dans le manuscrit.

La barre au-dessus des boutons prend une instruction facultative pour la
tentative suivante, jusqu’à 2 000 caractères ; un champ vide est la
continuation nue. Les trois pastilles rapides demandent plus de tension, un
dialogue plus profond ou plus de détail. La scène est enregistrée avant que
le modèle soit interrogé, pour que le modèle continue le texte que le serveur
détient effectivement. Si cet enregistrement échoue, la demande reste à la
maison jusqu’à ce que l’enregistrement réussisse.

Une continuation échouée dit que l’assistant n’a pas pu continuer et propose
un nouvel essai ; la prose existante reste intacte. Quand l’IA est
désactivée, l’avis porte le chip « L’IA est désactivée » — la cause est
l’interrupteur, pas une configuration cassée — et son lien **Ouvrir les
règles IA** mène à **Paramètres → Règles d’IA**. La tâche est servie par le
modèle lié à **Poursuivre le texte** sous **Paramètres → Règles d’IA**.

## Mode zen et raccourcis clavier

![La prose seule, avec l’explorateur et les panneaux écartés](../../../assets/screenshots/22-zen.png)

Le mode zen dégage le bureau. Il montre la prose, l’en-tête du manuscrit, les
compteurs du jour et de la session, un pomodoro de 25 minutes, les préréglages
de focus et un interrupteur plein écran. La barre de prompt reste accessible,
donc la continuation fonctionne dans le mode zen comme dans l’espace
d’écriture.

Entre en zen avec **F9** ou la porte **Focus (F9)** dans le ruban de
l’éditeur. Sors-en avec **Échap** ou le chip de sortie. Les deux directions
enregistrent d’abord le brouillon en attente ; un enregistrement échoué lève
la même protection rester ou abandonner au lieu de perdre des mots. Le
premier **Échap** en plein écran appartient au navigateur et quitte le plein
écran ; le suivant quitte le mode zen.

Les préréglages de focus estompent tout sauf le paragraphe courant, la phrase
courante, ou rien du tout. Le pomodoro ne vaut que pour la session : il n’est
pas stocké et ne survit pas à la sortie de la pièce.

| Raccourci | Où il fonctionne |
| --- | --- |
| `F9` | Basculer le mode zen dans l’espace d’écriture |
| `Échap` | Écarter une continuation en attente, fermer un dialogue ou un menu, ou quitter le mode zen |
| `Tab` | Accepter une continuation prête |
| `Entrée` | Envoyer une instruction dans la barre de prompt, ou une réponse dans l’entretien d’entité |
| `Maj` + `Entrée` | Ajouter une ligne au lieu d’envoyer |
| `↑` / `↓` | Déplacer d’une ligne une poignée de chapitre ou de scène ayant le focus |
| `Ctrl` + `B` | Basculer le gras sur la sélection dans l’éditeur (`Cmd` sur macOS) |
| `Ctrl` + `I` | Basculer l’italique sur la sélection dans l’éditeur (`Cmd` sur macOS) |

`Échap` est échelonné : une confirmation ouverte répond d’abord, puis le menu
derrière elle, puis la surface qui les contient. Dans la recherche de la
bibliothèque, le premier `Échap` efface le texte de recherche et le second
ferme le panneau.

## Fournisseurs, modèles et profils de sortie

![La carte du fournisseur configuré et le formulaire de création d’un fournisseur](../../../assets/screenshots/29-ai-rules.png)

Ouvre **Paramètres → Règles d’IA**. La page a trois sections fonctionnelles
plus un panneau de diagnostic :

1. **Fournisseurs et interfaces.** Ajoute un point de terminaison compatible
   OpenAI ou choisis un préréglage. Un point de terminaison local n’a besoin
   d’aucune clé ; un point distant en exige une. La clé est stockée dans le
   coffre à clés du système d’exploitation lorsqu’il y en a un, sinon chiffrée
   avec `NARRE_SECRET_KEY`. Elle n’est montrée en entier qu’une fois, à la
   création du fournisseur ; ensuite la carte montre un masque. Remplacer une
   clé est possible ; la clé stockée n’est jamais affichée à nouveau.
2. **Modèles de langue enregistrés.** Un modèle appartient à un fournisseur et
   porte l’identifiant de modèle que ce fournisseur connaît. Enregistre au
   moins un modèle pour utiliser un vrai fournisseur. Exactement un modèle
   est le modèle par défaut de l’atelier. **Tester la connexion** interroge le
   point de terminaison et signale la latence ou l’échec. Un fournisseur vers
   lequel des modèles pointent encore ne peut être supprimé tant que ces
   modèles n’ont pas été redirigés ou supprimés ; le modèle par défaut ne peut
   être supprimé tant qu’un autre modèle n’est pas devenu le modèle par
   défaut.
3. **Affectation en cascade des modèles par tâche.** Chacune des quatre lignes
   de tâche peut pointer vers son propre modèle et son propre profil de
   sortie : **Poursuivre le texte**, **Chat & recherche**, **Extraire les
   entités** et **Vérifier la cohérence**. **Chat & recherche** figure dans la
   liste parce que l’entretien d’entité utilise la tâche de chat, mais son
   propre panneau inspecteur n’est pas disponible dans cette version. Une
   tâche sans affectation suit la cascade, jusqu’au modèle par défaut ; quand
   rien n’est configuré, la tâche se lit comme non configurée et renvoie à
   **Paramètres → Règles d’IA**. La ligne d’audit en dessous est le test de
   connexion et n’est pas affectable.

Un **profil de sortie** fixe le nombre de tokens que la réponse peut réserver :

| Profil | Cible |
| --- | --- |
| Rapide | 1 024 tokens |
| Équilibré | 4 096 tokens |
| Textes longs | 12 288 tokens |
| Approfondi | 32 768 tokens |
| Personnalisé | ton propre nombre entier |

Une valeur personnalisée au-dessus de la limite de sortie connue du modèle
est refusée plutôt que bridée en silence. La ligne montre le nombre effectif
que le prochain appel utilisera.

Le panneau **Diagnostic système** signale quel pilote est actif et si le
dernier test de modèle a réussi. Sans aucun fournisseur configuré, chaque
tâche se lit comme non configurée et renvoie à **Paramètres → Règles d’IA** ;
l’instance démarre et le reste de l’application fonctionne. Configure un vrai
fournisseur quand tu veux une vraie sortie de modèle. Un fournisseur distant
reçoit le texte sur lequel on lui demande de travailler ; un point de
terminaison local le garde sur la machine.

La carte du pilote porte aussi l’interrupteur principal de l’IA elle-même.
**Désactiver l’IA** passe par la même confirmation que la configuration du
projet : le dialogue « Continuer sans IA ? » nomme ce qui reste désactivé —
la continuation, l’extraction, le contrôle de cohérence, l’entretien et la
recherche de sources — et seul son **Continuer** confirmé désactive l’IA.
Pendant que l’IA est désactivée, la carte porte l’avertissement « L’IA est
désactivée », chaque action d’IA signale que l’IA est désactivée, et
l’interrupteur de la carte se lit **Réactiver l’IA**. La réactivation n’exige
aucune confirmation ; sans fournisseur configuré, la carte montre alors
**Aucun modèle configuré** et renvoie à la section des fournisseurs.

## Savoir, planification, paramètres et prompts

Les quatre domaines restants sont plus étroits que la surface d’écriture,
mais chacun est vivant. Le savoir et la planification lisent les mêmes livres,
chapitres et scènes que l’espace d’écriture, donc un changement fait à un
endroit est visible à l’autre. Les paramètres et les prompts configurent
l’application autour du manuscrit : les paramètres contiennent les
préférences valables pour tout l’atelier, et les prompts modifient les
instructions que les tâches de modèle reçoivent.

### Savoir

**Savoir** ouvre le graphe de lore du livre. La sous-barre bascule entre trois
surfaces :

- **Graphe de lore** — le canon comme entités et relations typées. Les nœuds
  peuvent être cherchés, filtrés, zoomés et sélectionnés ; un nœud
  sélectionné ouvre son dossier. Les relations peuvent être tracées,
  modifiées et supprimées, et les entités en double peuvent être fusionnées
  (la source disparaît, ses relations pointent vers la survivante).
- **Dossiers** — les mêmes entités comme des pages. Un dossier porte le type,
  la description, les alias, les étiquettes, le statut et les relations liées.
  Les entités peuvent être créées à la main d’ici ou depuis le graphe ; une
  nouvelle entité peut porter jusqu’à douze relations, chacune résolue vers
  une entrée existante.
- **Sources & recherche** — du matériel de référence en texte brut (`.txt`,
  `.md` ou `.markdown`, jusqu’à 1 Mo). Les documents téléversés sont découpés
  en chunks et vectorisés pour la recherche sémantique. La recherche tourne en
  local sur `pgvector` ; les résultats sont des passages classés avec leur
  document et leur rang.

Le **dock Savoir** dans l’espace d’écriture exécute deux travaux adossés à un
modèle. **Extraire le chapitre** lit le chapitre actif et propose des entités
et des relations à valider ; chaque proposition est acceptée ou écartée, et
rien n’entre dans le canon tant qu’elle n’est pas acceptée. **Vérifier la
cohérence** cherche des contradictions dans tout le roman et liste des
constats ; un constat peut être pris en acte ou ignoré.

L’**entretien d’entité** est la surface d’IA guidée. Il pose des questions
adaptées au type d’entité, recueille un nom, des alias, des étiquettes, une
description et des relations, et construit une proposition. La proposition
est validée avant **Enregistrer comme entité** ; l’entretien lui-même
n’écrit rien dans la base de connaissances.

### Planification

**Planification** ouvre la chronologie et partage une sous-barre avec le
storyboard et la barre de causalité. Les trois lisent les mêmes scènes :

- **Chronologie & événements** — des événements avec une étiquette de date en
  texte libre, une position facultative, un lien de chapitre facultatif, une
  description et les personnages impliqués. Les événements se trient par
  leur position ; les fragments sans date restent à la fin comme des
  brouillons non ordonnés. Les filtres resserrent par personnage, chapitre ou
  présence d’une date.
- **Storyboard & structure dramatique** — les chapitres comme des cartes dans
  les étapes de l’une des cinq structures. Les cartes montrent le nombre de
  scènes, la progression en mots et le statut. Un chapitre peut être déplacé
  entre les étapes, et changer de structure propose un réordonnancement qui
  garde la position relative de chaque chapitre et propose sa nouvelle étape.
  Le zoom sur une scène est l’endroit où se fait la planification de scène :
  titre, enjeu, conflit, résolution et beats, enregistrés en retour dans le
  chapitre.
- **Barre de causalité** — la chaîne du conflit et de la résolution de chaque
  scène, avec les lacunes ouvertes nommées. C’est une lecture des vraies
  entrées de scènes, pas un plan séparé.

### Paramètres

**Paramètres** contient les choix valables pour tout l’atelier : la langue de
l’interface (English, Deutsch, français, ou suivre le navigateur),
l’apparence (clair, sombre ou système), le nom d’auteur et l’e-mail utilisés
dans les en-têtes de manuscrit et les méta-notes, l’objectif quotidien de
mots facultatif, et l’intervalle du contrôle des versions. Sa section
**Standard de l’atelier** contient les quatre réponses dont un nouveau livre
hérite — la typologie d’auteur, la forme dramatique, le rôle de l’IA et la
rigueur du canon. Les modifier s’applique aux livres créés ensuite, jamais
rétroactivement ; les overrides par livre restent dans les réglages du
livre. Les changements de langue et d’apparence s’appliquent immédiatement ;
une écriture refusée rétablit la valeur précédente. La même page renvoie à
**Règles d’IA** et aux **Prompts**.

### Prompts

**Paramètres → Prompts** est la surface avancée des prompts derrière les
tâches de modèle. Chaque prompt a un standard livré. Tu peux enregistrer un
override globalement ou pour un seul roman ; un override de roman hérite
du standard global tant qu’il n’a pas le sien. L’éditeur montre une diff
contre le standard, les variables disponibles, et un aperçu sans fournisseur
de ce que le gabarit rend.

**Tester le prompt** exécute un brouillon contre le fournisseur en conditions
réelles. Il envoie des données de test à ce fournisseur, et la réponse n’est
qu’un aperçu : elle n’est jamais reprise dans le manuscrit. L’enregistrement
est contrôlé. Un gabarit avec une erreur de syntaxe, une variable inconnue,
un marqueur obligatoire manquant ou une expression interdite est refusé avec
la raison. **Rétablir le standard** supprime un override. Si tu n’as pas
besoin de changer la formulation, le standard livré est le choix sûr.

## Et ensuite

- [Installer Narrare](install.md) — le conteneur, la base de données, les
  mises à jour et la restauration.
- [Dépannage](troubleshooting.md) — démarrage, origines, clés, extensions,
  mises à jour, et erreurs de fournisseur ou d’embedding.
- [Glossaire](glossary.md) — les termes utilisés par l’interface et par ce
  guide.
- [Index des capacités](../INDEX.md) — la liste générée des surfaces de
  l’application.
- [Inventaire des fonctions](../../features/INDEX.md) — chaque fonction et si
  elle existe déjà.
- [Feuille de route](../../../ROADMAP.md) — où en est le produit et ce qui
  vient ensuite.
