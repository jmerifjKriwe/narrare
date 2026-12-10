# Installer Narrare

Narrare est une seule image de conteneur. Elle sert l’interface et l’API sur
le port `8000`, et elle a besoin d’un PostgreSQL avec l’extension `vector`.
D’où vient cette base de données : c’est le seul choix à faire :

| Ta situation | Utilise |
| --- | --- |
| Tu le veux en marche en une minute | [l’installation Compose](#linstallation-compose) — la base de données vient avec |
| Tu fais déjà tourner un Postgres | [ta propre base de données](#ta-propre-base-de-données) — un conteneur, quatre valeurs |
| Tu fais tourner Unraid | [Unraid](#unraid) — un modèle, un conteneur |

Après l’installation, le [guide d’utilisation](guide.md) couvre l’application
elle-même. Si un démarrage, une écriture du navigateur ou une mise à jour est
refusé, la [page de dépannage](troubleshooting.md) nomme la cause.

Chaque voie exige un secret et un répertoire inscriptible :

```bash
# Génère la clé une fois. Elle chiffre les clés de fournisseurs que tu stockes
# dans l’application — dans l’assistant de configuration ou sous Paramètres →
# Règles d’IA. Une nouvelle clé rend les anciennes illisibles, alors garde-la
# avec tes sauvegardes.
docker run --rm --entrypoint /app/.venv/bin/python \
  ghcr.io/jmerifjkriwe/narrare:latest \
  -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

L’IA est facultative, et le premier démarrage s’en occupe lui-même : l’étape
de connexion (« Connexion ») de l’assistant de configuration prend un modèle
de langage — un préréglage ou ta propre saisie de point de terminaison — et
un modèle d’embedding pour la recherche de sources : soit un téléchargement
du catalogue qui se déverrouille derrière la case de licence Gemma, soit ton
propre point de terminaison. Les deux connexions sont testées avant que
l’assistant continue. La voie explicite pour passer outre est « Continuer
sans IA » : après une confirmation, elle met en place l’instance sans IA, et
chaque action d’IA reste désactivée jusqu’à ce que tu réactives l’IA sous
**Paramètres → Règles d’IA**. Une clé saisie dans l’assistant a besoin d’un
endroit où être stockée : le coffre à clés du système d’exploitation
lorsqu’il y en a un, sinon le chiffrement avec `NARRE_SECRET_KEY` — avec ni
l’un ni l’autre, la configuration refuse la clé et nomme ce qui manque. Les
modèles peuvent aussi être ajoutés ou modifiés après le premier démarrage
sous **Paramètres → Règles d’IA** ; la section [Embeddings](#embeddings)
explique le côté embedding, et les variables d’environnement ci-dessous
restent l’alternative sans interface.

## L’installation Compose

Pour une machine sans PostgreSQL propre. Télécharge
`docker-compose.release.yml` depuis la racine du dépôt, mets-le dans un
répertoire vide, et écris un `.env` à côté :

```dotenv
NARRE_SECRET_KEY=<la clé générée ci-dessus>
# Facultatif: change le port, ou les identifiants de la base de données.
# NARRE_PORT=8000
# NARRE_DB_PASSWORD=narrare
# L’IA est facultative. L’assistant de configuration demande les modèles au
# premier démarrage ; ces variables en configurent un à la place, sans
# interface. Laisse-les non définies et configure un modèle sous Paramètres →
# Règles d’IA après le premier démarrage.
# Un modèle d’embedding peut aussi être nommé ici — voir Embeddings ci-dessous.
# NARRE_EMBEDDING_PROVIDER=openai-compatible
# NARRE_EMBEDDING_MODEL=...
# Un nom d’hôte non loopback ou une IP LAN, ou un proxy inverse, doit aussi
# être nommé comme origine de navigateur (scheme://host[:port]; IPv6 entre
# crochets):
# NARRE_ALLOWED_ORIGINS=http://192.168.1.50:8000
```

```bash
docker compose -f docker-compose.release.yml up -d
```

Quand `NARRE_ALLOWED_ORIGINS` n’est pas défini, le fichier Compose la déduit
de `NARRE_PORT` pour les deux graphies loopback, pour qu’un port modifié
garde les écritures locales du navigateur fonctionnelles. Un
`NARRE_ALLOWED_ORIGINS` explicite **remplace** cette liste déduite : inclus
toi-même `http://localhost:<NARRE_PORT>` et `http://127.0.0.1:<NARRE_PORT>`
lorsque l’accès loopback sur un port personnalisé est voulu, plus tout nom
d’hôte non loopback ou toute IP LAN (par exemple
`http://192.168.1.50:8000`) ou toute origine de proxy inverse
(`scheme://host[:port]`, séparées par des virgules pour plusieurs ; les hôtes
IPv6 gardent leurs crochets, par exemple `http://[::1]:8000`).

`NARRE_IMAGE` dans `.env` épingle l’image ; laisse-la de côté et elle suit
`ghcr.io/jmerifjkriwe/narrare:latest`. Pour épingler une version exacte,
tire-la par digest lorsque les notes de version en enregistrent un — les
versions construites par étiquette à partir de la v0.6.2 enregistrent le
digest de l’image construite depuis leur étiquette et contrôlée avant
publication — avec `docker pull ghcr.io/jmerifjkriwe/narrare@sha256:…`, et
définis `NARRE_IMAGE` sur ce digest. Les v0.6.0 et v0.6.1 n’enregistrent
aucun digest.

Ouvre <http://localhost:8000> (ou le port défini comme `NARRE_PORT`). Deux
volumes sont créés : `pgdata` contient la base de données, `backups` contient
la sauvegarde prise avant chaque mise à jour du schéma. Les deux t’appartiennent
— une copie d’eux est une sauvegarde complète.

## Ta propre base de données

Un conteneur. Narrare parle à la base de données à travers six variables, dont
trois sont obligatoires :

| Variable | Signification |
| --- | --- |
| `NARRE_DB_HOST` | le nom d’hôte ou l’IP du serveur, vu depuis le conteneur |
| `NARRE_DB_NAME` | une base de données existante et vide |
| `NARRE_DB_USER` | un utilisateur qui peut créer des tables **et des extensions** dedans |
| `NARRE_DB_PASSWORD` | facultatif ; un serveur en authentification trust n’en a pas besoin |
| `NARRE_DB_PORT` | facultatif, vaut `5432` par défaut |
| `NARRE_DB_SSLMODE` | facultatif : `disable`, `allow`, `prefer`, `require`, `verify-ca`, `verify-full` |

`NARRE_DATABASE_URL` (une URL complète) remplace les six si tu préfères une
seule valeur.

**La base de données doit pouvoir fournir `vector`, `pg_trgm` et `unaccent`.**
Une simple image `postgres:17` ne le peut pas : elle ne livre pas pgvector.
Vérifie avant de démarrer :

```sql
SELECT name FROM pg_available_extensions WHERE name IN ('vector', 'pg_trgm', 'unaccent');
```

Trois lignes signifient que Narrare peut démarrer. Si on dit à Narrare de
démarrer contre un serveur qui ne peut pas les fournir, il refuse au démarrage
et nomme l’extension manquante ; il ne tourne pas à moitié configuré.

```bash
docker run -d --name narrare --restart unless-stopped -p 8000:8000 \
  --add-host=host.docker.internal:host-gateway \
  -e NARRE_DB_HOST=192.168.1.10 \
  -e NARRE_DB_NAME=narrare \
  -e NARRE_DB_USER=narrare \
  -e NARRE_DB_PASSWORD='…' \
  -e NARRE_SECRET_KEY='…' \
  -v /srv/narrare/backups:/backups \
  ghcr.io/jmerifjkriwe/narrare:latest
```

Si tu l’atteins par un nom d’hôte non loopback ou une IP LAN (par exemple
`http://192.168.1.50:8000`), ou par un proxy inverse, ajoute
`-e NARRE_ALLOWED_ORIGINS=http://192.168.1.50:8000` : les requêtes du
navigateur qui modifient l’état sont refusées sauf si leur `Origin` est
autorisée, et les origines loopback sur les ports 3100 et 8000 sont les
seules valeurs par défaut. Un proxy inverse utilise sa propre origine
`https://…` — voir [Proxy inverse et TLS](reverse-proxy.md) pour placer un
proxy terminant TLS et authentifiant devant Narrare. Tout port publié autre
que 8000 change l’origine du navigateur ; définis
`NARRE_ALLOWED_ORIGINS=http://<host>:<port>` en conséquence.

## La vérification des versions

Narrare peut te dire quand une version plus récente existe. Elle est
facultative, et deux variables la contrôlent :

| Variable | Signification |
| --- | --- |
| `NARRE_UPDATE_CHECK_URL` | facultatif ; la source de versions. Défini-la sur `off` pour désactiver le contrôle |
| `NARRE_UPDATE_CHECK_CACHE_SECONDS` | facultatif ; combien de temps une réponse est mise en cache, vaut `3600` par défaut. `0` désactive le cache |

L’installation Compose transmet les deux depuis `.env`, avec l’URL publique
des versions et une heure comme valeurs par défaut.

## Embeddings

La recherche de documents et les citations du chat sont classées par un modèle
d’embedding. Il est facultatif : sans lui, Narrare démarre, et la recherche,
le téléversement et les citations du chat disent qu’aucun modèle d’embedding
n’est configuré et renvoient à **Paramètres → Règles d’IA**. La voie normale
est un profil dans l’application : **Paramètres → Règles d’IA → Embeddings**
liste le catalogue, télécharge une entrée dans le répertoire des modèles —
chaque carte nomme d’abord ses minimums de RAM et de disque, et le
téléchargement refuse un disque qui ne peut pas la contenir — et active le
profil. Les variables d’environnement ci-dessous sont l’alternative sans
interface : une installation configurée avant le premier démarrage, ou sans
navigateur sous la main.

- `fake` est un outil de développement pour les tests et les démos sans clé.
  Il n’exige aucune clé et il est déterministe, mais il fait correspondre des
  mots, pas du sens ; il ne sert qu’avec `NARRE_ALLOW_FAKE=1`, jamais dans une
  installation normale.
- `openai-compatible` utilise un vrai modèle à travers l’API `/embeddings` en
  forme OpenAI. Il exige `NARRE_EMBEDDING_MODEL` ; un point de terminaison
  distant exige aussi `NARRE_EMBEDDING_API_KEY`, tandis qu’un serveur sur cette
  machine n’en a pas besoin. `NARRE_EMBEDDING_BASE_URL` vaut
  `https://api.openai.com/v1` par défaut, et `NARRE_EMBEDDING_DIMENSIONS`
  demande facultativement à un fournisseur capable de troncature moins que
  les dimensions natives du modèle. `NARRE_EMBEDDING_BATCH_SIZE` fixe combien
  de textes une requête transporte ; 16 est un point de départ — baisse-la si
  ton modèle est lent.

`openai-compatible` atteint un modèle à travers un point de terminaison que tu
exploites ou loues : Ollama, llama.cpp, vLLM ou une API cloud. Le modèle qui
a mesuré le mieux dans notre [banc d’essai d’embedding](../../superpowers/reports/embedding-eval/RESULTS.md)
sur le corpus v2 est `granite-embedding:278m` : R@1 0.833 en 768 dimensions,
et le plus petit nombre de paramètres mesuré sur ce corpus. Une configuration
de point de terminaison qui le sert :

```dotenv
NARRE_EMBEDDING_PROVIDER=openai-compatible
NARRE_EMBEDDING_BASE_URL=http://192.168.1.20:11434/v1
NARRE_EMBEDDING_MODEL=granite-embedding:278m
# Un conteneur atteint l’hôte du point de terminaison par une adresse comme
# celle-ci ; à l’intérieur du conteneur, 127.0.0.1 est le conteneur lui-même.
# Tout hôte non loopback exige une clé, même si le serveur ignore sa valeur.
# Sans conteneur, http://127.0.0.1:11434/v1 n’en exige aucune.
NARRE_EMBEDDING_API_KEY=local-model
```

Ce sont des réglages pour un point de terminaison à toi ; rien ici n’est une
valeur par défaut. Sans `NARRE_EMBEDDING_PROVIDER`, l’instance démarre non
configurée et les surfaces d’IA qui vectorisent le disent.

L’installation Compose transmet les six réglages depuis `.env` ; le conteneur
unique les prend comme drapeaux `-e`. Un corpus appartient à une génération,
et un changement de profil dans l’application est le passage entre
générations : activer un autre profil marque chaque document de l’ancien
comme périmé — exclu de la recherche et du chat, compté dans le nombre de
périmés de la section — et le travail de réintégration en arrière-plan les
déplace dans la nouvelle génération, un document à la fois, chaque document
déplacé de nouveau interrogeable immédiatement. Le travail démarre dans
l’application, depuis le bouton **Réintégrer (n)** de la page des sources ou
la section Embeddings elle-même ; rien n’est retéléversé.

*(2026-12-06 : un modèle d’environnement modifié est l’échange propre de
l’installation.)* L’application ne gère pas un modèle défini par
`NARRE_EMBEDDING_*` — aucun profil ne le couvre et aucun travail ne suit un
changement. Le chemin de réparation reste l’application : active un profil
sous **Paramètres → Règles d’IA → Embeddings**, chaque document
d’environnement compte comme périmé, et le travail en arrière-plan déplace le
corpus dans la génération de ce profil. Au niveau environnement, les
anciennes règles tiennent : un changement de largeur refuse la recherche et
le téléversement purement et simplement, et deux modèles de même largeur sont
indiscernables pour le garde-fou, donc un échange de même largeur mélange
leurs vecteurs en silence — la voie par profil n’a pas cet angle mort, parce
que chaque profil est une génération à lui seul.

## Modèles de chat depuis l’environnement

Un modèle configuré sous **Paramètres → Règles d’IA** est la voie normale. Le
niveau environnement est une alternative pour une installation sans
interface : il lit `NARRE_LLM_PROVIDER` et, lorsqu’il nomme
`openai-compatible`, le point de terminaison en dessous. Avec ni l’un ni
l’autre, l’instance démarre non configurée et chaque action d’IA dit
qu’aucun modèle n’est configuré et renvoie à **Paramètres → Règles d’IA**.
L’interrupteur propre de l’utilisateur se lit avant ce niveau : une instance
mise en place avec « Continuer sans IA » garde chaque modèle désactivé — un
modèle configuré par l’environnement inclus — jusqu’à ce que l’IA soit
réactivée sous **Paramètres → Règles d’IA**.

```dotenv
NARRE_LLM_PROVIDER=openai-compatible
NARRE_LLM_BASE_URL=http://192.168.1.20:11434/v1
NARRE_LLM_MODEL=llama3.1
# Tout hôte non loopback exige une clé à ce niveau, même si le serveur ignore
# sa valeur ; seuls localhost, 127.0.0.1, ::1 et host.docker.internal peuvent
# l’omettre.
NARRE_LLM_API_KEY=local-model
```

L’installation Compose transmet les quatre valeurs depuis `.env` ; le
conteneur unique les prend comme drapeaux `-e`. `NARRE_LLM_BASE_URL` vaut
`https://api.openai.com/v1` par défaut — juste pour un fournisseur cloud,
faux pour un serveur LAN. `NARRE_LLM_MODEL` est obligatoire dès que
`openai-compatible` est nommé, et une installation LAN doit aussi définir sa
propre URL de base : un modèle et une clé sans elle envoient chaque requête à
OpenAI.

Le niveau diffère d’un profil de fournisseur en un point qui compte pour un
modèle auto-hébergé sur le LAN : le niveau environnement accepte un point de
terminaison `http://` sur une autre machine — il y demande une clé, mais pas
TLS. Sur `http://`, cette clé n’est qu’un substitut : elle traverse le LAN en
clair, alors utilise une valeur jetable que le serveur accepte, jamais un
vrai secret. Un profil de fournisseur créé dans l’application refuse un point
de terminaison `http://` non loopback, parce que la clé traverserait le
réseau en clair ; cette voie exige `https://`. Un modèle LAN en http
seulement est donc joignable par ce niveau et pas par un profil.

## Unraid

Le modèle vit dans le dépôt sous `deploy/unraid/narrare.xml`. Ajoute-le par
**Docker → Add Container**, ou colle son adresse dans le champ du modèle. Il
demande les six variables de base de données ci-dessus, plus
`NARRE_SECRET_KEY`, un chemin d’hôte pour `/backups` (par exemple
`/mnt/user/appdata/narrare/backups`), et le `NARRE_ALLOWED_ORIGINS` obligatoire
(les champs `openai-compatible` facultatifs pour les embeddings et le niveau
de chat d’environnement siègent sous **advanced**). L’IA reste facultative :
une instance sans fournisseur démarre et dit qu’aucun modèle n’est configuré.

L’interface web d’Unraid est normalement une adresse LAN, que les valeurs par
défaut loopback ne couvrent pas. Sur une nouvelle installation, saisis
l’origine exacte que tu parcours, par exemple `http://192.168.1.50:8000`
(`scheme://host[:port]`, séparées par des virgules pour plusieurs ; les hôtes
IPv6 gardent leurs crochets). Lors d’une mise à jour depuis une version
antérieure, définis le même champ sur l’adresse que tu ouvres effectivement ;
tant qu’il ne correspond pas, la configuration et chaque écriture du
navigateur sont refusées avec 403. Un proxy inverse utilise sa propre origine
`https://…` — voir [Proxy inverse et TLS](reverse-proxy.md). Les `ExtraParams`
stockés du conteneur suivent la même règle de mise à jour : un conteneur
existant garde ceux avec lesquels il a été créé à travers les mises à jour
d’image, donc le mappage `--add-host=host.docker.internal:host-gateway` que
ce modèle transporte n’apparaît que lorsque le conteneur est recréé depuis le
modèle mis à jour.

La base de données ne fait *pas* partie du modèle : pointe `NARRE_DB_HOST`
sur le nom de conteneur de ton Postgres (les deux conteneurs sur le même
réseau Docker) ou sur l’adresse de l’hôte. Ce Postgres doit avoir pgvector —
le modèle courant `postgresql16` ne l’a pas, alors utilise une image pgvector
ou ajoute l’extension.

## Mise à jour

L’application migre son propre schéma au démarrage, et avant d’appliquer
toute révision, elle écrit un `pg_dump` dans `/backups`. Rien d’autre n’est
requis :

```bash
docker compose -f docker-compose.release.yml pull
docker compose -f docker-compose.release.yml up -d
```

Un conteneur unique est **recréé, pas redémarré** : `docker restart` garde
l’ancienne image et son environnement, donc il ne met pas à jour. Tire,
supprime et relance-le avec les drapeaux qu’il avait déjà :

```bash
docker pull ghcr.io/jmerifjkriwe/narrare:latest
docker rm -f narrare
docker run -d --name narrare --restart unless-stopped -p 8000:8000 \
  --add-host=host.docker.internal:host-gateway \
  -e NARRE_DB_HOST=… \
  -e NARRE_DB_NAME=narrare \
  -e NARRE_DB_USER=narrare \
  -e NARRE_DB_PASSWORD='…' \
  -e NARRE_SECRET_KEY='…' \
  -v /srv/narrare/backups:/backups \
  ghcr.io/jmerifjkriwe/narrare:latest
```

Garde tes valeurs de base de données existantes. Une mise à jour n’a besoin
d’aucune variable d’IA : une instance sans fournisseur démarre et dit
qu’aucun modèle n’est configuré. Une exception exige ta main : une
installation qui porte encore `NARRE_LLM_PROVIDER=fake` ou
`NARRE_EMBEDDING_PROVIDER=fake` depuis une version antérieure (le modèle
Unraid livrait autrefois la première comme valeur par défaut) doit retirer
ces valeurs — ou les remplacer par de vrais fournisseurs — avant que la
nouvelle image démarre. Le factice ne répond que sous `NARRE_ALLOW_FAKE=1`,
et l’API refuse un `fake` explicite sans l’interrupteur, en nommant les deux
variables.

Deux choses à savoir :

- **Prends d’abord ta propre copie.** La sauvegarde automatique ne tourne que
  lorsqu’il y a des révisions en attente et que la base de données contient
  déjà des tables ; c’est un filet de sécurité, pas un plan de sauvegarde.
- **Une sauvegarde échouée arrête la mise à jour.** Si `pg_dump` ne peut pas
  écrire (un mauvais propriétaire sur `/backups`, un disque plein), Narrare
  refuse de migrer et dit quel chemin a échoué. C’est délibéré : une mise à
  jour sans copie restaurable est la seule chose que cette application ne
  fera jamais en silence.

## Restauration

L’installation Compose garde les sauvegardes dans un volume nommé, le
conteneur unique dans le répertoire que tu as monté. Dans les deux cas, le
fichier est une archive personnalisée `pg_dump` :

```bash
# compose: narrare_backups est le volume que le fichier déclare
docker run --rm -v narrare_backups:/backups:ro --entrypoint ls \
  ghcr.io/jmerifjkriwe/narrare:latest -l /backups
# conteneur unique: le chemin passé à -v
ls /srv/narrare/backups        # narrare-20261106T180300123456.dump
```

`pg_restore` doit atteindre la base de données, et l’image en porte la
version 18 (assez récente pour tout serveur à partir de 16). Lance-le depuis
l’image, sur le réseau où se trouve ta base de données, avec les sauvegardes
montées en lecture seule :

```bash
docker run --rm --network narrare_default \
  -v narrare_backups:/backups:ro \
  --entrypoint pg_restore ghcr.io/jmerifjkriwe/narrare:latest \
  --clean --no-owner \
  --dbname='postgresql://narrare:PASSWORD@postgres:5432/narrare' \
  /backups/narrare-20261106T180300123456.dump
```

`--clean` remplace ce que contient la sauvegarde, alors restaure dans la base
de données que tu veux écraser. `narrare_default` est le réseau du projet
Compose ; pour un conteneur unique, utilise le réseau où se trouve ton
PostgreSQL et son nom de conteneur ou son hôte.
