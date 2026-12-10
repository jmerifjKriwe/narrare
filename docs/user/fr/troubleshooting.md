# Dépannage

La plupart des échecs de Narrare disent ce qui ne va pas dans l’interface et
proposent l’action qui répare. Cette page couvre les échecs qui exigent
l’environnement autour de l’application : le démarrage, les origines du
navigateur, la clé secrète, les extensions de la base de données, les mises à
jour et les restaurations, et la frontière des modèles.

Les commandes et variables d’installation exactes vivent sur la
[page d’installation](install.md) ; cette page y renvoie plutôt que de les
répéter. Pour un tour de l’application elle-même, voir le
[guide d’utilisation](guide.md).

## D’abord, lire le message et les journaux

La page qui a échoué nomme généralement la cause : une connexion refusée, une
extension manquante, une clé rejetée par le fournisseur, ou un modèle qui
n’est plus configuré. Le panneau **Diagnostic système** sous **Paramètres →
Règles d’IA** signale le pilote actif et le dernier test de modèle.

Le journal du conteneur porte les erreurs de démarrage et de requêtes qui
n’atteignent jamais une page :

```bash
# compose
docker compose -f docker-compose.release.yml logs -f app

# conteneur unique
docker logs -f narrare
```

## Narrare ne démarre pas

Le processus refuse au démarrage plutôt que de tourner à moitié configuré.
Cherche la cause nommée dans le journal :

- **La base de données est injoignable.** `NARRE_DB_HOST`, le port, les
  identifiants ou le réseau du conteneur sont faux. Pour l’installation
  Compose, la base de données fait partie du projet Compose ; pour ta propre
  base de données, confirme que l’adresse est joignable depuis le conteneur
  Narrare, pas seulement depuis l’hôte.
- **Une extension requise est manquante.** Narrare refuse de démarrer et
  nomme l’extension manquante. La base de données doit fournir `vector`,
  `pg_trgm` et `unaccent` ; une simple image `postgres:17` ne livre pas
  pgvector. La [section base de données](install.md#ta-propre-base-de-données)
  a la requête de contrôle et l’exigence que l’utilisateur de la base de
  données peut créer des tables et des extensions.
- **`NARRE_EMBEDDING_BATCH_SIZE` n’est pas un nombre entier d’au moins 1.** La
  valeur est refusée au démarrage avec la variable nommée — au lieu d’une
  trace d’erreur nue, ou, pour un nombre inférieur à 1, d’un échec local au
  premier téléversement. Laisse-la non définie pour la valeur par défaut de
  16 textes par requête.
- **`NARRE_EMBEDDING_DIMENSIONS` n’est pas un nombre entier d’au moins 1.** La
  valeur est refusée au démarrage avec la variable nommée — au lieu d’une
  trace d’erreur nue, ou, pour un nombre inférieur à 1, d’un refus du
  fournisseur au premier téléversement. Laisse-la non définie pour garder la
  largeur native du modèle.
- **`NARRE_LLM_PROVIDER=openai-compatible` est à moitié configuré.** Le niveau
  environnement refuse le démarrage lorsque `NARRE_LLM_MODEL` manque, et
  lorsque `NARRE_LLM_API_KEY` manque pour un point de terminaison sur une
  autre machine. Un serveur local peut omettre la clé. La
  [section niveau environnement](install.md#modèles-de-chat-depuis-lenvironnement)
  couvre les quatre valeurs et pourquoi un serveur LAN a besoin de sa propre
  URL de base.
- **Un fournisseur `fake` explicite sans l’interrupteur de développement.**
  Narrare refuse de démarrer et nomme `NARRE_ALLOW_FAKE`. C’est le reste
  d’une installation qui a mis à jour avec `NARRE_LLM_PROVIDER=fake` ou
  `NARRE_EMBEDDING_PROVIDER=fake` encore définis : retire ces valeurs pour
  démarrer sans IA, ou définis l’interrupteur pour le développement. La
  [section mise à jour](install.md#mise-à-jour) a les détails.
- **`NARRE_ALLOWED_ORIGINS` est invalide.** Une origine mal formée arrête le
  démarrage au lieu de transformer chaque écriture du navigateur en 403. Une
  origine est exactement `scheme://host[:port]` : ni chemin, ni requête, ni
  fragment, ni slash final, ni information d’utilisateur. Les hôtes IPv6
  gardent leurs crochets.
- **Le port est déjà pris.** Change `NARRE_PORT` dans le `.env` Compose, ou
  le port publié sur le conteneur unique.
- **Le répertoire des sauvegardes n’est pas inscriptible.** Corrige le
  propriétaire ou le montage ; une mise à jour ne peut pas prendre sa
  sauvegarde d’avant mise à jour sans lui.

## Chaque écriture du navigateur est refusée avec 403

Une requête du navigateur qui modifie l’état doit porter un en-tête `Origin`
autorisé. Les lectures sûres fonctionnent toujours, c’est pourquoi
l’interface peut se charger pendant que la création, l’enregistrement, la
configuration et les autres écritures échouent. L’API répond `403` avec
`cross-origin request refused`.

Les origines loopback sur les ports 3100 et 8000 sont toujours autorisées.
Tout autre schéma, hôte ou port publié doit être nommé exactement :

- une adresse LAN : `NARRE_ALLOWED_ORIGINS=http://192.168.1.50:8000` ;
- un proxy inverse : sa propre origine `https://…` ;
- plusieurs origines : une liste séparée par des virgules ;
- IPv6 : garde les crochets, par exemple `http://[::1]:8000`.

Un `NARRE_ALLOWED_ORIGINS` explicite dans le fichier Compose **remplace** la
valeur que le fichier Compose déduirait de `NARRE_PORT` ; inclus la graphie
loopback que tu utilises toi-même lorsque tu le définis. Sur Unraid, la
configuration et chaque écriture du navigateur restent refusées tant que le
champ ne correspond pas à l’adresse que tu ouvres effectivement. Les sections
[Compose](install.md#linstallation-compose), [propre base de
données](install.md#ta-propre-base-de-données) et
[Unraid](install.md#unraid) ont le champ dans son contexte.

## La clé secrète est manquante, modifiée ou perdue

`NARRE_SECRET_KEY` est générée une fois et gardée avec les sauvegardes. C’est
la clé de chiffrement des clés de fournisseurs stockées dans la base de
données plutôt que dans un coffre à clés du système d’exploitation.

- **Une nouvelle clé rend les anciennes clés de fournisseurs illisibles.** Le
  fournisseur existe toujours, mais sa clé ne peut pas être déchiffrée.
  Restaure l’ancienne clé, ou remplace la clé du fournisseur sous
  **Paramètres → Règles d’IA**.
- **Une base restaurée peut perdre le côté coffre à clés.** Si
  l’installation d’origine a stocké une clé dans le coffre à clés du système
  d’exploitation, une restauration sur une autre machine ou un coffre à clés
  vidé ne peut pas la produire. Ressaisis la clé de ce fournisseur.
- **Aucun coffre à clés n’est disponible.** Si le système d’exploitation
  n’a pas de coffre à clés utilisable et que `NARRE_SECRET_KEY` n’est pas
  définie, stocker une clé de fournisseur est refusé avec un message qui
  nomme le problème de coffre à clés, jamais la clé. Définis la clé secrète
  (les instructions d’installation en génèrent une) ou rends un coffre à clés
  disponible. Une clé stockée qui ne peut plus être lue est l’autre échec : ce
  message nomme la ligne du fournisseur, toujours jamais la clé.

Une clé manquante ne supprime jamais un brouillon. Seule la configuration du
fournisseur est touchée.

## Extensions de la base de données

Narrare a besoin de `vector`, `pg_trgm` et `unaccent`. Si l’une manque, il
refuse au démarrage et la nomme ; il ne tourne pas à moitié configuré.
L’utilisateur de la base de données doit pouvoir créer les extensions, et le
serveur doit effectivement les livrer. Utilise une image pgvector ou installe
l’extension dans ton PostgreSQL, comme décrit sous [ta propre base de
données](install.md#ta-propre-base-de-données).

## Mise à jour, sauvegarde et restauration

Narrare migre son propre schéma au démarrage. Avant d’appliquer les révisions
en attente, elle écrit un `pg_dump` dans `/backups`, mais seulement lorsque la
base de données contient déjà des tables. Cette sauvegarde est un filet de
sécurité, pas un plan de sauvegarde : prends ta propre copie avant une mise à
jour.

- **Une sauvegarde échouée arrête la mise à jour.** Si la sauvegarde ne peut
  pas écrire — un mauvais propriétaire sur `/backups`, un disque plein —
  Narrare refuse de migrer et nomme le chemin. Corrige la cause et redémarre
  le conteneur ; le schéma est inchangé.
- **Le volume des sauvegardes est la sauvegarde.** Dans l’installation
  Compose, c’est le volume `backups` ; dans le conteneur unique, c’est le
  répertoire monté à `/backups`. Une copie de ce volume (et du volume de la
  base de données) est une sauvegarde complète.
- **Restaure dans la base de données que tu veux écraser.** La sauvegarde est
  une archive personnalisée `pg_dump`. Restaure-la avec le `pg_restore` de
  l’image, qui est en version 18 et lit tout serveur à partir de 16.
  `--clean` remplace ce que contient la sauvegarde.

Les commandes exactes et le nom du réseau Compose sont sous
[Mise à jour](install.md#mise-à-jour) et [Restauration](install.md#restauration).

## Le fournisseur ne répond pas

Le texte d’erreur nomme généralement lequel de ces cas s’est produit :

- **« Le point de terminaison est injoignable. »** Vérifie l’URL de base et
  que le service tourne. Si Narrare tourne dans un conteneur et que le modèle
  tourne sur l’hôte, `localhost` pointe sur le conteneur ; utilise une
  adresse que le conteneur peut joindre — les installations livrées mappent
  l’hôte comme `host.docker.internal`, et sur Unraid un conteneur existant
  garde ses `ExtraParams` stockés à travers les mises à jour d’image, donc ce
  nom ne se résout qu’une fois le conteneur recréé depuis le modèle mis à jour.
- **« Le fournisseur d’IA n’a pas accepté la clé enregistrée. »** Remplace la
  clé du fournisseur sous **Paramètres → Règles d’IA**. La clé stockée n’est
  jamais montrée à nouveau.
- **« Aucune clé n’est enregistrée pour le fournisseur d’IA de cette tâche. »**
  La clé a été retirée, le coffre à clés a été vidé, ou `NARRE_SECRET_KEY` a
  changé. Ressaisis-la.
- **« Le coffre à clés sécurisé du système a refusé la requête. »** Aucun
  coffre à clés utilisable et aucune clé secrète ne sont configurés ; voir
  [la section clé secrète](#la-clé-secrète-est-manquante-modifiée-ou-perdue).
- **« Le fournisseur d’IA a échoué. »** Le fournisseur a répondu avec une
  erreur. Réessaie, puis vérifie le statut ou le quota du fournisseur lui-même.

**Tester la connexion** sur une carte de modèle interroge le point de
terminaison directement et signale la latence ou le code d’échec. Un test
échoué vise l’adresse, la clé ou le fournisseur, pas le manuscrit.

## L’IA est désactivée

**« L’IA est désactivée pour ce compte. Le chemin du retour passe par
Paramètres → Règles d’IA. »** Le chip de continuation se lit « L’IA est
désactivée » ; la carte des règles d’IA porte le même titre. C’est
l’interrupteur propre de l’utilisateur, pas une configuration cassée : chaque
action d’IA refuse avec le même message — la continuation, l’extraction, le
contrôle de cohérence, l’entretien et la recherche de sources sont désactivés
jusqu’à ce que tu les réactives.

Le correctif est l’interrupteur lui-même. Ouvre **Paramètres → Règles d’IA** ;
la carte du pilote dans la section **Diagnostic système** se lit **Réactiver
l’IA**. La réactivation n’exige aucune confirmation. Si aucun fournisseur
n’est encore configuré, la carte se lit alors **Aucun modèle configuré** et
renvoie à la section des fournisseurs, où un fournisseur et un modèle
s’ajoutent. Désactiver à nouveau l’IA passe par la même confirmation que la
configuration du projet (« Continuer sans IA ? »).

Une installation neuve atteint cet état délibérément : le lien **Continuer
sans IA** de l’assistant de configuration (« Continuer sans IA ») met en
place l’instance sans IA après une confirmation, et le même interrupteur est
sa voie de retour.

## Un modèle ou une tâche n’est pas configuré

- **« Aucun fournisseur d’IA n’est encore configuré pour cette tâche. »**
  Affecte un modèle à la tâche sous **Paramètres → Règles d’IA → Affectation
  en cascade des modèles par tâche**, ou configure d’abord un fournisseur et
  un modèle.
- **Aucun modèle d’embedding n’est configuré.** Le téléversement d’une source,
  la recherche et les citations du chat le disent et renvoient à
  **Paramètres → Règles d’IA**. L’instance démarre quand même.
- **« Le modèle d’IA de cette tâche n’est plus configuré. »** Le modèle a été
  supprimé ou son fournisseur a été retiré. Enregistre-le à nouveau ou pointe
  la tâche sur un autre modèle. Une tâche sans affectation suit la cascade.
- **« Des modèles pointent encore vers ce fournisseur. »** Déplace ou supprime
  ces modèles avant de supprimer le fournisseur.
- **« C’est le modèle par défaut. »** Fais d’un autre modèle le modèle par
  défaut avant de supprimer celui-ci.

Sans aucun fournisseur, le démarrage est valide et chaque action d’IA se lit
comme non configurée, avec un lien vers **Paramètres → Règles d’IA**. Les
surfaces sans IA continuent de fonctionner ; configure un vrai point de
terminaison quand tu veux une vraie sortie de modèle.

## Limites de débit

**« Trop de requêtes en peu de temps. »** Attends l’intervalle que le message
nomme ou que le quota du fournisseur se réinitialise. Le test en direct de
l’éditeur de prompts autorise une exécution par fenêtre de 30 secondes ; une
seconde exécution immédiate est refusée plutôt qu’envoyée. Un fournisseur peut
aussi limiter le débit indépendamment de Narrare. Aucun brouillon ne se perd
par un refus de limite de débit.

## Le modèle d’embedding a changé

La page des sources dit « Le profil d’embedding a changé. » et marque les
documents touchés « sur l’ancienne génération » : ils sont exclus de la
recherche et du chat jusqu’à leur déplacement. C’est délibéré — les vecteurs
faits par un modèle ne peuvent pas être comparés à ceux faits par un autre —
et rien ne se perd : les documents et leurs textes sont toujours là, et le
téléversement continue de fonctionner.

Quand le changement était un profil activé dans l’application, le correctif
est celui de l’application : appuie sur **Réintégrer (n)** sur la page des
sources — ou **Relancer** dans la section Embeddings après un arrêt — et le
travail en arrière-plan réintègre les documents périmés dans la génération du
profil actif, un à la fois, chaque document déplacé de nouveau interrogeable
immédiatement. Rien n’est retéléversé.

Un modèle d’environnement modifié est l’exception. *(2026-12-06 :
l’installation fait cet échange elle-même.)* L’application ne gère pas un
modèle défini par `NARRE_EMBEDDING_*` — le modifier ne marque aucun document
et ne démarre aucun travail. Le chemin de réparation reste l’application :
active un profil sous **Paramètres → Règles d’IA → Embeddings** — chaque
document d’environnement compte alors comme périmé, et le travail en
arrière-plan déplace le corpus dans la génération de ce profil. Au
niveau environnement, les anciennes règles tiennent : un changement de
largeur refuse la recherche et le téléversement purement et simplement, et un
changement de même largeur mélange deux modèles en silence. Le reste de
l’application n’est pas touché.

Pour une instance neuve, choisis le modèle avant le premier téléversement :
`granite-embedding:278m` a mesuré le meilleur taux de premier résultat (R@1
0.833), et la [section Embeddings](install.md#embeddings) a les réglages et le
rapport.

## L’interface signale le service local comme injoignable

Une page qui ne peut pas joindre l’API le dit et garde ton texte là où il
est :

- **La bibliothèque n’a pas pu être chargée.** Le service local ne répond pas.
  Vérifie que le conteneur tourne, puis réessaie.
- **L’enregistrement automatique a échoué.** Les mots restent dans l’éditeur
  jusqu’à ce qu’un nouvel essai réussisse. L’indicateur d’enregistrement de la
  coquille dit **Échec de l’enregistrement** ; un changement de scène ou de
  route demande avant d’abandonner le brouillon non enregistré.
- **Une continuation a échoué.** La prose existante reste intacte ;
  **Réessayer** commence une nouvelle tentative.
- **Un changement a eu lieu ailleurs.** Un message que la structure ou
  l’enregistrement a changé dans une autre fenêtre signifie que la page
  détient une copie plus ancienne. Charge la copie fraîche et répète le
  changement.
