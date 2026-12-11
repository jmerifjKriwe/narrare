# Proxy inverse et TLS

Narrare n’a aucune connexion, et l’utilisateur local fixe n’est pas une
authentification : chaque requête qui atteint l’API est le propriétaire
local, qu’elle arrive par un proxy ou directement au port. L’image lie
`0.0.0.0`, et le fichier Compose publie le port sur chaque interface d’hôte,
tandis que le garde-fou d’origine ne refuse que les écritures du navigateur
inter-origines — une requête sans en-tête `Origin` le passe. Quiconque peut
donc joindre directement le port 8000 a un accès de propriétaire, avec ou
sans proxy. Garde ce port sur un réseau de confiance — localhost, ton réseau
domestique ou un VPN — et, lorsqu’un proxy inverse terminant TLS et
authentifiant se trouve devant lui, restreins l’accès direct au port du
backend comme décrit ci-dessous, pour que le proxy ne puisse pas être
contourné. N’expose pas le port à Internet tel quel. La
[politique de sécurité](../../../SECURITY.md#threat-model) énonce ce modèle
de menace en entier.

## Placer un proxy inverse devant Narrare

Le proxy est la couche terminant TLS et authentifiante devant Narrare ; le
navigateur ouvre alors sa propre origine `https://…`. Cette origine n’est pas
couverte par les valeurs par défaut, alors nomme-la exactement dans
`NARRE_ALLOWED_ORIGINS` : les requêtes du navigateur qui modifient l’état sont
refusées sauf si leur `Origin` est autorisée.

### Restreindre l’accès direct au port du backend

Un proxy à lui seul ne sécurise pas un backend exposé. Quiconque peut encore
joindre directement le port publié de Narrare contourne entièrement
l’authentification du proxy et a un accès de propriétaire — nommer l’origine
du proxy dans `NARRE_ALLOWED_ORIGINS` n’empêche pas cela, car ce réglage
régit les en-têtes `Origin` du navigateur sur les écritures, tandis qu’une
requête directe sans `Origin` passe le garde-fou et que chaque requête est
le propriétaire local. Lorsque l’authentification réside au proxy, l’accès
direct au port du backend doit donc être restreint au proxy — plus à tous
les clients de confiance que tu autorises délibérément, sachant que chacun
d’eux a un accès de propriétaire sans passer par le proxy :

- **Proxy sur le même hôte** — publie le port uniquement en loopback. Dans
  le fichier Compose, remplace l’entrée `ports` par :

  ```yaml
  - "127.0.0.1:${NARRE_PORT:-8000}:8000"
  ```

  Pour le conteneur unique, publie plutôt avec `-p 127.0.0.1:8000:8000` au
  lieu de `-p 8000:8000`. Un proxy tournant sur l’hôte atteint alors Narrare
  à `127.0.0.1:<port>`, et rien hors de l’hôte ne peut joindre le port
  directement.

- **Proxy dans un conteneur séparé ou sur un autre hôte** — restreins le
  port publié par le pare-feu de l’hôte ou le groupe de sécurité cloud, pour
  qu’il n’accepte les connexions que depuis l’adresse source du proxy (et
  depuis tous les clients de confiance que tu conserves délibérément). Cela
  maintient sa propre connexion fonctionnelle pendant que tous les autres
  sont écartés du port ; une liaison loopback couperait plutôt un proxy sur
  un autre hôte, alors utilise la restriction par source dans cette
  topologie.

Pour l’installation Compose, définis l’origine du proxy dans `.env` :

```dotenv
# L’adresse que tu ouvres dans le navigateur, à travers le proxy:
NARRE_ALLOWED_ORIGINS=https://narrare.example.com
```

Quand `NARRE_ALLOWED_ORIGINS` n’est pas défini, le fichier Compose la déduit
de `NARRE_PORT` pour les deux graphies loopback. Une valeur explicite
**remplace** cette liste déduite, alors inclus toi-même
`http://localhost:<NARRE_PORT>` et `http://127.0.0.1:<NARRE_PORT>` lorsque
l’accès loopback sur un port personnalisé est toujours voulu, à côté de
l’origine du proxy.

Pour le conteneur unique, passe la même origine comme drapeau :

```bash
-e NARRE_ALLOWED_ORIGINS=https://narrare.example.com
```

Là, les origines loopback sur les ports 3100 et 8000 sont les seules valeurs
par défaut, donc l’origine du proxy doit être nommée en plus.

Une origine est `scheme://host[:port]`. Plusieurs origines sont séparées par
des virgules, et les hôtes IPv6 gardent leurs crochets, par exemple
`http://[::1]:8000`. Tout autre schéma, hôte ou port publié en dehors des
origines loopback doit être nommé exactement — une origine de proxy incluse.

## Unraid

Unraid demande `NARRE_ALLOWED_ORIGINS` comme champ obligatoire. Saisis-y
l’origine exacte que tu parcours ; un proxy inverse utilise sa propre origine
`https://…`. Tant que le champ ne correspond pas à l’adresse que tu ouvres
effectivement, la configuration et chaque écriture du navigateur sont refusées
avec 403. La [section Unraid](install.md#unraid) a le champ dans son contexte.

## Alternatives à un proxy

Sans proxy, tiens la frontière directement, comme le décrit la
[politique de sécurité](../../../SECURITY.md#threat-model) :

- publie le port sur localhost, ou restreins-le par le pare-feu de l’hôte,
  sauf si tu veux partager l’instance ;
- garde-le sur un réseau de confiance — localhost, ton réseau domestique, ou
  un VPN — pour que le port de l’API ne soit joignable que là.

Avec un proxy, ces restrictions ne sont pas remplacées par lui : la liaison
loopback ou la restriction par source au moyen du pare-feu ou du groupe de
sécurité décrite ci-dessus reste requise, parce que quiconque peut joindre
directement le port du backend a un accès de propriétaire sans passer par
l’authentification du proxy.

Dans les deux cas, le port de l’API reste la frontière : quiconque peut le
joindre a ton accès, parce qu’il n’y a aucune connexion derrière lui.

## Quand chaque écriture est refusée avec 403

Une origine fausse ou manquante se manifeste par des écritures refusées, pas
par une page qui ne se charge pas : les lectures sûres fonctionnent toujours,
tandis que la création, l’enregistrement et la configuration échouent avec
`403` et `cross-origin request refused`. La
[section 403 de la page de dépannage](troubleshooting.md#chaque-écriture-du-navigateur-est-refusée-avec-403)
liste les cas — adresse LAN, proxy inverse, plusieurs origines, IPv6 — et ce
qu’il faut nommer pour chacun.

## Un avertissement séparé sur les points de terminaison des modèles

Un proxy devant Narrare ne change pas la règle pour un point de terminaison de
modèle joint par le réseau. Le niveau environnement accepte un point de
terminaison `http://` sur une autre machine, mais sur `http://` la clé qu’il
demande traverse le LAN en clair, alors utilise une valeur jetable que le
serveur accepte, jamais un vrai secret ; un profil de fournisseur créé dans
l’application refuse un point de terminaison `http://` non loopback et exige
`https://`. La
[section niveau environnement](install.md#modèles-de-chat-depuis-lenvironnement)
a les détails.
