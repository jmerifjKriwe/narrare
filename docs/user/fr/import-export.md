# Importation et exportation

Narrare peut sortir un livre d’une instance comme une archive portable, et un
opérateur peut faire entrer une telle archive dans une autre instance par
l’API. Seule la sortie a une porte dans l’interface : **il n’y a pas de bouton
d’importation dans cette version**. Exporter depuis la bibliothèque est la
voie normale pour l’utilisateur ; importer, et exporter vers un répertoire sur
le serveur, sont des opérations d’opérateur décrites ci-dessous.

## Exporter un manuscrit

Ouvre le menu rapide d’un livre sur la bibliothèque — depuis le héros de la
bibliothèque ou une carte de livre — et choisis **Exporter**. Le livre se
télécharge comme un fichier ZIP nommé `<title-slug>.zip` (le slug de son
titre), et la ligne du dernier export du menu montre la date d’export.

L’archive contient tout le livre au format d’échange de Narrare : un index
`metadata.json` (titre, auteur, genre, quatrième de couverture et langue
lorsqu’ils sont présents — plus un `title_en` d’affichage seulement lorsqu’il
est présent — les chapitres dans leur ordre, et les relations entre entrées de
la base de connaissances par nom), un fichier Markdown par chapitre sous
`chapters/` dont le frontmatter porte le titre et la position du chapitre, et
son `id` et son horodatage `updated` lorsqu’il les a, et un fichier Markdown
par entrée de la base de connaissances sous `kb/` dont le frontmatter porte
son type, son nom, ses alias et ses étiquettes, de même avec `id` et `updated`
lorsqu’ils sont présents. Rien d’autre n’est emballé : le ZIP est le texte du
livre et ses entrées de connaissances, lisibles hors de Narrare comme des
fichiers ordinaires.

## Déplacer un projet entre instances

Déplacer un projet signifie l’exporter sur l’instance source et importer
l’archive sur l’instance cible. La moitié export est le téléchargement depuis
la bibliothèque ci-dessus ; sur un serveur que tu contrôles, tu peux aussi
exporter directement dans un répertoire.

### Chemins serveur dans l’installation packagée

Un chemin serveur est un chemin vu depuis l’intérieur du conteneur de
Narrare, pas un chemin sur l’hôte. L’image packagée tourne sous UID 99
(GID 100), et le `docker-compose.release.yml` monte seulement le volume
`backups` sur `/backups` et le volume `models` sur `/var/lib/narrare/models` :
il n’y a pas de répertoire de données général pour les archives, et un
répertoire qui n’existe que sur l’hôte est invisible pour l’API. Un export
par chemin vers un emplacement non monté et non inscriptible est refusé
comme non inscriptible, et un import par chemin depuis un tel emplacement
est refusé comme n’étant pas un répertoire lisible. Monte ton propre
répertoire d’archives avant d’utiliser le mode par chemin :

Crée le répertoire sur l’hôte avec UID 99 (GID 100) du conteneur comme
propriétaire, pour que Narrare puisse y écrire les exports et en lire les
imports — par exemple avec
`install -d -o 99 -g 100 /srv/narrare/archives`, exécuté par un utilisateur
autorisé à changer le propriétaire du répertoire — puis ajoute cette ligne
à la liste `volumes` du service `app` dans `docker-compose.release.yml`, à
côté des lignes `backups` et `models` existantes :

```yaml
      - /srv/narrare/archives:/archives
```

Modifier le fichier Compose seul ne monte rien dans le conteneur en cours
d’exécution. Applique le changement — par exemple avec
`docker compose -f docker-compose.release.yml up -d`, comme dans les
instructions d’installation — pour que le conteneur du service `app` soit
recréé avec le volume supplémentaire, avant d’utiliser les exemples
d’archives ci-dessous.

Pour le conteneur unique, recrée-le en passant à la place
`-v /srv/narrare/archives:/archives` ; un conteneur en cours d’exécution
ne peut pas recevoir de montage supplémentaire. Les chemins de
conteneur utilisés ci-dessous — `/archives/exports/…` et
`/archives/imports/…` — sont alors les
mêmes répertoires sur l’hôte sous `/srv/narrare/archives/…` : récupère-y un
export par chemin et place-y un répertoire d’import, lisible par UID 99.
Hors conteneur, utilise à la place du `/archives` monté n’importe quel
répertoire dans lequel le processus Narrare peut écrire (export) ou
qu’il peut lire (import).

Sur un serveur avec ce montage, tu peux aussi exporter directement dans un
répertoire :

```bash
curl -X POST http://localhost:8000/api/writing/novels/<novel_id>/export \
  -H 'Content-Type: application/json' \
  -d '{"mode": "path", "path": "/archives/exports/my-book"}'
```

Le mode par chemin répond avec un reçu JSON nommant le répertoire écrit et le
nombre de chapitres et d’entrées qu’il contient. La cible ne doit pas déjà
contenir de fichiers : un répertoire existant non vide est refusé plutôt
qu’écrasé, donc un export ne rétrécit jamais ce qu’un précédent a écrit.

La moitié import n’a pas de surface dans l’interface — c’est un appel API.
Comme un téléversement, qui crée un nouveau livre :

```bash
curl -X POST http://localhost:8000/api/writing/novels/import \
  -F archive=@my-book.zip
```

Depuis un répertoire côté serveur portant la même disposition à la place —
place le répertoire exporté sur l’hôte à
`/srv/narrare/archives/imports/my-book`, lisible par UID 99, et nomme son
chemin de conteneur :

```bash
curl -X POST http://localhost:8000/api/writing/novels/import \
  -F path=/archives/imports/my-book
```

Nommer un livre existant fusionne l’archive dedans au lieu d’en créer un
nouveau — ajoute `novel_id` à l’une ou l’autre forme :

```bash
curl -X POST http://localhost:8000/api/writing/novels/import \
  -F archive=@my-book.zip -F novel_id=<existing_novel_id>
```

Exactement une source est requise — un téléversement `archive` ou un `path`
serveur, pas les deux. Sans `novel_id`, l’archive devient un nouveau livre ;
avec lui, ses chapitres et ses entrées fusionnent dans le livre nommé. Un
import réussi répond `201` avec un rapport de ce qui était nouveau, révisé,
déjà à jour, renommé, ou refusé comme conflit.

Deux limites de taille bornent un import, et elles mesurent des choses
différentes. Un fichier d’archive téléversé peut faire au plus 20 000 000
d’octets ; les téléversements plus grands sont refusés avant l’analyse avec
`413`. Quelle que soit la source, les fichiers de l’archive ensemble peuvent
s’étendre jusqu’à 100 000 000 d’octets au plus — un ZIP surtout textuel peut
s’étendre bien au-delà de sa taille téléversée, donc le total étendu est
plafonné séparément et refusé par son nom lorsqu’il est dépassé.

Les refus qu’un opérateur rencontre, à l’import :

- `404` — la cible de fusion nommée par `novel_id` n’existe pas ou n’est pas à toi.
- `409` — `setup required` : un import de nouveau livre est arrivé avant que
  la configuration au premier lancement ait créé l’utilisateur auquel ses
  lignes appartiennent. Termine la configuration, puis réessaie.
- `413` — l’archive téléversée fait plus de 20 000 000 d’octets ; la limite
  vise le fichier d’archive lui-même, et réexporter le même livre donne la
  même archive, donc elle reste au-dessus de la limite. Mets le répertoire
  exporté dans le répertoire d’archives monté de l’instance cible — à
  `/srv/narrare/archives/imports/…` sur l’hôte, nommé dans le conteneur
  `/archives/imports/…`, comme dans la
  [section Chemins serveur](#chemins-serveur-dans-linstallation-packagée)
  ci-dessus — et importe-le par ce chemin serveur à la place : le contrôle
  de 20 Mo ne vise que les téléversements, tandis que le plafond étendu de
  100 000 000 d’octets s’applique toujours.
- `422` — la requête ou l’archive est en faute, et le corps dit laquelle : un
  champ nommé lorsque `archive`/`path` ont été donnés tous les deux ou aucun,
  ou que le chemin serveur n’est pas un répertoire lisible, ou le fichier
  d’archive fautif avec la raison lorsque l’archive est illisible ou mal
  formée — y compris une dont les fichiers s’étendent au-delà de 100 000 000
  d’octets.

Sur un export par chemin, les refus correspondants sont `404` pour un livre
qui n’existe pas, `409` avec le code `target_not_empty` lorsque le répertoire
cible contient déjà des fichiers, et `422` nommant le champ `path` lorsqu’aucun
chemin n’est donné, que le chemin n’est pas inscriptible, ou qu’il nomme un fichier
existant. Un répertoire cible qui n’existe pas encore est créé.

## Ce que ce n’est pas

Cette page concerne le déplacement d’une archive de projet Narrare entre
instances. Ce n’est pas l’importation de manuscrit : faire entrer un manuscrit
existant dans un nouveau livre est une fonction séparée que cette version ne
montre pas encore — **Apporter un manuscrit existant** dans l’assistant de
configuration reste désactivé et le dit, comme
[l’enregistre la section configuration du guide d’utilisation](guide.md#premier-lancement-lassistant-de-configuration).
Un import d’archive attend le format propre de Narrare, celui qu’un export
écrit ; il ne lit pas un fichier de manuscrit libre.
