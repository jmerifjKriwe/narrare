# Glossaire

Le vocabulaire que l’interface et le [guide d’utilisation](guide.md)
utilisent. Chaque entrée nomme le sens que l’application donne au mot, pas une
définition littéraire générale.

**Atelier** — toute l’installation locale de Narrare et l’espace de travail de
l’unique utilisateur à l’intérieur. Les « réglages de l’atelier » sont les choix
qui s’appliquent à chaque livre, par opposition aux réglages propres d’un livre.

**Enregistrement automatique** — l’enregistrement automatique par l’espace
d’écriture de la scène active. Il tourne après une courte pause dans la frappe
(800 ms), signale **Enregistrement …**, **Enregistré automatiquement** ou
**Échec de l’enregistrement automatique**, et garde un brouillon non enregistré
dans l’éditeur quand une écriture échoue. Ce n’est pas un historique de
révisions.

**Beat** — une courte entrée de planification dans la ligne d’une scène dans
le zoom de scène du storyboard. Un beat se valide avec Entrée ou une virgule et
décrit un tournant que la scène doit prendre.

**Canon** — les faits sur le monde de l’histoire que la base de connaissances
traite comme établis : les entités, leurs descriptions, et leurs relations.
Les propositions d’extraction n’entrent dans le canon qu’une fois acceptées.

**Rigueur du canon** — un réglage du projet de 1 (libre, écarts expérimentaux
permis) à 5 (tolérance zéro pour les contradictions). Il énonce avec quelle
rigueur traiter les contradictions avec des faits établis.

**Causalité** — la relation de cause à effet entre les scènes : le conflit et
la résolution d’une scène forcent la suivante, plutôt qu’une suite d’événements
« et puis ». La rigueur du canon énonce comment traiter les contradictions avec
des faits établis ; la barre de causalité de la planification montre la chaîne de
chaque scène, nomme les lacunes ouvertes, et reflète les vraies entrées de
scènes plutôt qu’un plan séparé.

**Chapitre** — un conteneur de scènes, avec un titre, une position dans le
roman et une cible de mots facultative. Un chapitre peut être vide.

**Chunk** — un passage d’une source téléversée, stocké et vectorisé pour que la
recherche sémantique puisse le trouver. La page des sources signale le nombre
de chunks par document.

**Vérification de cohérence** — un travail adossé à un modèle qui lit le roman
et liste les contradictions comme constats. Un constat peut être pris en acte
ou ignoré ; le contrôle ne modifie pas le manuscrit.

**Continuation** — une prose qu’un modèle écrit sous la scène courante. Elle
arrive comme texte fantôme et ne fait pas partie du manuscrit tant qu’elle
n’est pas acceptée.

**Modèle de démonstration** — l’un des romans d’exemple proposés pendant la
configuration. Une démo arrive avec ses chapitres et ses personnages ; son titre
et son genre sont fixés par le modèle.

**Dossier** — la page d’une entité : son type, sa description, ses alias, ses
étiquettes, son statut, et les relations qui lui sont liées.

**Forme dramatique** — la structure choisie pour un roman : l’arc classique en
trois actes, le Voyage du héros, la grille de beats Save the Cat, la structure
en cinq actes ou la structure en sept points. Le storyboard dispose les
chapitres dans les étapes de cette forme.

**Embedding** — la représentation vectorielle du texte qui rend la recherche
sémantique possible. Le modèle d’embedding se configure séparément du modèle de
texte ; s’il change, le corpus stocké doit être vectorisé à nouveau avant que la
recherche et le téléversement fonctionnent.

**Entité** — une entrée typée dans la base de connaissances, comme un
personnage, un lieu, un objet, une faction, un événement, un système, une
chronologie ou une entrée générique. Les entités sont liées par des relations.

**Extraction** — le travail qui lit un chapitre et propose des entités et des
relations. Chaque proposition est acceptée ou écartée dans le dock Savoir avant
d’entrer dans le canon.

**Texte fantôme** — la continuation grise et provisoire montrée sous la prose.
`Tab` l’accepte, `Échap` l’écarte, et la frappe le fait disparaître. Ce n’est
jamais une modification non enregistrée du manuscrit.

**Graphe de lore** — la surface visuelle de la base de connaissances : les
entités comme des nœuds, les relations comme des arêtes, avec la recherche, les
filtres, le zoom et un dossier pour le nœud sélectionné.

**Modèle** — un modèle de langage enregistré sous un fournisseur, identifié par
l’identifiant de modèle du fournisseur. Un modèle est le modèle par défaut de
l’atelier ; les tâches peuvent pointer sur les leurs.

**Profil de sortie** — le budget de tokens affecté aux réponses d’une tâche :
Rapide, Équilibré, Textes longs, Approfondi, ou un nombre entier
personnalisé. Le nombre effectif s’affiche à côté de la tâche.

**Override** — un prompt enregistré qui remplace le standard livré, soit
globalement, soit pour un seul roman. Un override de roman hérite du standard
global tant qu’il n’a pas le sien.

**Prompt** — l’instruction qu’une tâche de modèle reçoit. Sous **Paramètres →
Prompts**, c’est un gabarit modifiable avec des variables, un aperçu et un
contrôle d’enregistrement. Dans l’espace d’écriture, l’instruction de la barre
de prompt est la courte orientation facultative pour la prochaine
continuation.

**Barre de prompt** — la barre flottante dans l’espace d’écriture et dans le mode
zen qui lance une continuation, porte une instruction facultative et offre les
trois pastilles rapides (plus de tension, dialogue plus profond, plus de
détail).

**Fournisseur** — un point de terminaison configuré qui sert des modèles, comme
un service compatible OpenAI ou un serveur local. Un fournisseur porte un nom,
une URL de point de terminaison et, pour un service distant, une clé API.

**Relation** — un lien typé entre deux entités, comme « allié de », « situé
dans » ou « mentor de ». Une relation a une direction, un type et une note
facultative.

**Scène** — l’unité d’écriture. Une scène appartient à un chapitre, porte la
prose ainsi que son propre lieu et son propre temps dans l’histoire, et c’est
sur elle que travaillent l’enregistrement automatique, la continuation et le
nombre de mots.

**Planification de scène** — le zoom de scène du storyboard : le titre, l’enjeu,
le conflit, la résolution et les beats d’une scène, enregistrés dans le
chapitre avant ou pendant l’écriture de la prose.

**Bibliothèque** — la surface d’accueil qui liste les romans comme des
couvertures avec leur progression, leur nombre de mots, leur statut et leur
dernière modification. C’est aussi là qu’un nouveau livre se crée.

**Source** — un document de référence en texte brut téléversé (`.txt`, `.md` ou
`.markdown`, jusqu’à 1 Mo). Les sources sont découpées en chunks, vectorisées et
interrogeables ; ce ne sont pas des entités.

**Storyboard** — la surface de planification qui montre les chapitres comme des
cartes dans les étapes de la forme dramatique choisie, avec le nombre de
scènes, la progression en mots et le statut, un réordonnancement de structure
et un zoom de scène.

**Tâche** — l’un des travaux de modèle qui peuvent recevoir un modèle et un
profil de sortie, comme **Poursuivre le texte**, **Extraire les entités** ou
**Vérifier la cohérence**.

**Chronologie** — la surface de chronologie : des événements avec une étiquette
de date en texte libre, une position facultative et un lien de chapitre, une
description et les personnages impliqués. Les événements sans position restent
à la fin comme des brouillons non ordonnés.

**Typologie** — la posture d’auteur choisie pendant la configuration :
l’Explorateur (Pantser), l’Hybride (Plantser) ou l’Architecte (Plotter). C’est
un réglage du projet, pas un mode d’écriture.

**Instance non configurée** — une instance sans modèle ni fournisseur
d’embedding configuré. Elle démarre et les surfaces sans IA fonctionnent ;
chaque action d’IA dit qu’aucun modèle n’est configuré et renvoie à
**Paramètres → Règles d’IA**.

**Espace d’écriture** — la surface d’écriture en trois colonnes : l’explorateur
de manuscrit, l’éditeur et l’inspecteur. C’est là que les scènes s’écrivent et
que vivent la continuation et le mode zen.

**Mode zen** — la pièce de focus qui masque l’encombrement de l’espace
d’écriture et montre la prose, les compteurs, le pomodoro, les préréglages de
focus et la barre de prompt.
