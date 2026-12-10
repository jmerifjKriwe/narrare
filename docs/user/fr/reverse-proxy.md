# Proxy inverse et TLS

Narrare n’a aucune connexion, et l’utilisateur local fixe n’est pas une
authentification. L’image lie `0.0.0.0`, et le fichier Compose publie le port
sur chaque interface d’hôte, tandis que le garde-fou d’origine ne refuse que
les écritures du navigateur inter-origines. La frontière est donc le port de
l’API : quiconque peut joindre ce port a ton accès. Garde-le sur un réseau de
confiance — localhost, ton réseau domestique ou un VPN — ou place devant lui
un proxy inverse terminant TLS et authentifiant, et ne l’expose pas à Internet
tel quel. La [politique de sécurité](../../../SECURITY.md#threat-model)
énonce ce modèle de menace en entier.

## Placer un proxy inverse devant Narrare

Le proxy est la couche terminant TLS et authentifiante devant Narrare ; le
navigateur ouvre alors sa propre origine `https://…`. Cette origine n’est pas
couverte par les valeurs par défaut, alors nomme-la exactement dans
`NARRE_ALLOWED_ORIGINS` : les requêtes du navigateur qui modifient l’état sont
refusées sauf si leur `Origin` est autorisée.

Pour l’installation Compose, définis l’origine du proxy dans `.env` :

```dotenv
# L’adresse que tu ouvres dans le navigateur, à travers le proxy:
NARRE_ALLOWED_ORIGINS=https://narrare.example.com
```

Quand `NARRE_ALLOWED_ORIGINS` n’est pas défini, le fichier Compose la déduit
de `NARRE_PORT` pour les deux graphies loopback. Une valeur explicite
**remplace** cette liste déduite, alors inclue toi-même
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

Un proxy est une façon de tenir la frontière, pas la seule. La
[politique de sécurité](../../../SECURITY.md#threat-model) nomme les
alternatives :

- publie le port sur localhost, ou restreins-le par le pare-feu de l’hôte,
  sauf si tu veux partager l’instance ;
- garde-le sur un réseau de confiance — localhost, ton réseau domestique, ou
  un VPN — pour que le port de l’API ne soit joignable que là.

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
