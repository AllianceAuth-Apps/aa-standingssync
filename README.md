<div align="center">

<h1>Standings Sync</h1>

Get your alliance standings and war targets on all your alts.<br>
Built for Alliance Auth.

[![release](https://img.shields.io/pypi/v/aa-standingssync?label=release)](https://pypi.org/project/aa-standingssync/)
[![python](https://img.shields.io/pypi/pyversions/aa-standingssync)](https://pypi.org/project/aa-standingssync/)
[![alliance auth](https://img.shields.io/badge/alliance_auth-5.x-blue)](https://gitlab.com/allianceauth/allianceauth)
[![CI/CD](https://github.com/AllianceAuth-Apps/aa-standingssync/actions/workflows/ci-cd.yaml/badge.svg)](https://github.com/AllianceAuth-Apps/aa-standingssync/actions/workflows/ci-cd.yaml)
[![codecov](https://codecov.io/github/AllianceAuth-Apps/aa-standingssync/graph/badge.svg?token=DskwtnkOXR)](https://codecov.io/github/AllianceAuth-Apps/aa-standingssync)

**[Installation](#installation)** · **[User Guide](#user-guide)** · **[Discord](https://discord.gg/zmh52wnfvM)**

<img src="https://raw.githubusercontent.com/AllianceAuth-Apps/aa-standingssync/main/assets/characters.png" width="700" alt="Standings Sync characters page">
<br><br>

</div>

## Features

- **Alliance standings**: Sync alliance contacts to your characters outside the alliance, so that e.g. jump freighter pilots can see who is blue and who is a threat
- **War targets**: Sync the current war targets of the alliance to your alts, so that e.g. scouts can spot them right away
- **Multiple alliances**: Choose for each alt which of your alliances it syncs with
- **Contact list pruning**: Optionally filter and compress the alliance contacts before they are synced, to stay below EVE Online's limit of 1,024 personal contacts per character
- **Automatic updates**: The standings of your alts are kept up to date automatically
- **War overview**: See the current wars of all your alliances and corporations

> [!NOTE]
> Standings Sync is an app for [Alliance Auth](https://gitlab.com/allianceauth/allianceauth), the popular community platform for managing EVE Online groups. You need a running Alliance Auth installation to use it.

Characters | Wars
:--: | :--:
[![Characters](https://raw.githubusercontent.com/AllianceAuth-Apps/aa-standingssync/main/assets/characters.png)](https://raw.githubusercontent.com/AllianceAuth-Apps/aa-standingssync/main/assets/characters.png) | [![Wars](https://raw.githubusercontent.com/AllianceAuth-Apps/aa-standingssync/main/assets/wars.png)](https://raw.githubusercontent.com/AllianceAuth-Apps/aa-standingssync/main/assets/wars.png)

*All characters, organizations and wars shown are fake.*

### Limitations

- **Alliances only**: Contacts and war targets can currently only be synced from an alliance, not from a corporation

## Installation

### Step 1 - Check prerequisites

Standings Sync needs the app [django-eveuniverse](https://github.com/AllianceAuth-Apps/django-eveuniverse) to function. Please make sure it is installed before continuing.

### Step 2 - Install app

Make sure you are in the virtual environment (venv) of your Alliance Auth installation. Then install the newest release from PyPI:

```bash
pip install aa-standingssync
```

### Step 3 - Update EVE Online API application

Add the following scopes to the EVE Online application used by your Auth installation:

- `esi-alliances.read_contacts.v1`
- `esi-characters.read_contacts.v1`
- `esi-characters.write_contacts.v1`

### Step 4 - Configure settings

Add `'standingssync'` to `INSTALLED_APPS`.

Add the following lines to your `local.py` to enable the regular sync:

```python
CELERYBEAT_SCHEDULE["standingssync.run_regular_sync"] = {
    "task": "standingssync.tasks.run_regular_sync",
    "schedule": 7200,  # 2 hours
}
```

You can add additional settings if you want to change any defaults, e.g. to enable syncing of war targets. See [Settings](#settings) for the full list.

### Step 5 - Finalize installation

Run migrations & copy static files:

```bash
python manage.py migrate
python manage.py collectstatic --noinput
```

Restart your supervisor services for Auth.

### Step 6 - Load wars

Load the current wars from ESI, so that they can be shown on the wars page:

```bash
python manage.py standingssync_load_wars
```

The wars are loaded in the background, which should take a few minutes. If you skip this step, they are loaded with the next regular sync.

### Step 7 - Set up permissions

Define who can use the app and who can add alliances. See [Permissions](#permissions) for details.

### Step 8 - Add an alliance

Finally, add the alliance you want to sync with. See [Adding an alliance](#adding-an-alliance) for details.

Congratulations! You are now ready to use Standings Sync!

## Updating

```bash
pip install -U aa-standingssync

python manage.py migrate

python manage.py collectstatic --noinput
```

Finally restart your AA supervisor services.

If wars have not been loaded before, you can load them right away with the following command. Otherwise they are loaded with the next regular sync.

```bash
python manage.py standingssync_load_wars
```

## User Guide

### Adding an alliance

Users need an alliance they can sync with. To add one, you need the permission to add alliances and a character that is a member of the alliance.

1. Open Standings Sync and click **Add Alliance**
2. Select the character. The app uses it to fetch the contacts of the alliance.

The app then starts fetching the contacts. Wait a minute and reload the page to see the result.

The sync only works as long as you keep the permission and own that character on Auth.

Repeat these steps for each alliance you want to add. To replace the character of an alliance, repeat them with another character of the same alliance.

### Syncing characters

The Characters page shows all alliances you can sync with. These are the alliances that have been added and that you have a character in.

Click **Add Character** next to an alliance and select the character that should get its contacts. The character must meet these conditions:

- It is not a member of the alliance itself, as members can already see the alliance contacts
- It is not syncing with another alliance. To switch, remove it from sync first.
- It has blue standing with the alliance, directly or through its corporation or alliance. The minimum is defined by `STANDINGSSYNC_CHAR_MIN_STANDING`.

> [!WARNING]
> By default, all personal contacts of a synced character are replaced with the alliance contacts. Contacts you added yourself are lost.

Sync ends when you click **Remove**. It also ends automatically when a character no longer meets the conditions, its token is no longer valid, or you no longer have a character in the alliance or the permission to use the app. You are notified when that happens.

Synced contacts stay on the character when sync ends. You can remove them in the game if you no longer need them.

### War targets

Syncing of war targets is turned off by default. To enable it, set `STANDINGSSYNC_ADD_WAR_TARGETS` to `True`.

War targets are added with a standing of -10. To also add the targets of wars that have been declared but not started yet, turn on `STANDINGSSYNC_WAR_TARGETS_INCLUDE_PENDING`. These get a standing of -5 until the war starts.

Each synced character needs a contact label with the name `WAR TARGETS`, which you create in the game. The app uses it to find and remove war targets once a war is over. The Characters page shows a hint when the label is missing.

> [!TIP]
> To sync war targets only and keep your personal contacts, set `STANDINGSSYNC_REPLACE_CONTACTS` to `False`. Contacts that are also war targets are still overwritten, and removed when the war is over.

### Wars

The Wars page shows the current wars of all alliances and corporations you have a character in. This includes pending wars and wars that finished within the last 24 hours. Your own organizations are marked with "You".

The badges in the sidebar and in the menu show how many active and pending wars you have. Wars are shown even if syncing of war targets is turned off.

### Admin site

Admins can do the following in the "Standings Sync" section of the admin site:

- **Sync managers**: See all alliances with their sync status, start a sync, define [contact filters](#contact-filters), or remove an alliance
- **Synced characters**: See all characters with their sync status, start a sync, or remove a character from sync
- **Eve contacts**: See the contacts of all alliances
- **Eve wars**: See all known wars, or load them with the "Update now" button

> [!CAUTION]
> The action "Delete all contacts of selected synced characters" removes all personal contacts of these characters in the game.

#### Contact filters

You can choose which contacts of an alliance are synced. Open the alliance under **Sync managers** and turn on the filters you need. They are applied at the next sync and don't affect war targets.

If an alliance has more than 1,024 contacts, the Characters page shows "Sync offline: Too many contacts". Turn on filters until the number is below the limit.

Name | Description
-- | --
Compress contacts | Removes contacts that make no difference for the effective standing
Exclude character contacts | Removes all contacts that are characters
Exclude negative standings | Removes all contacts with negative standing
Exclude positive standings | Removes all contacts with positive standing
Unmask war targets | Removes contacts that would hide the standing of a war target

## Permissions

Name | Purpose | Code
-- | -- | --
Can add synced character | Access the app and sync your own characters. Everyone who should use the app needs this permission, e.g. the Member state. | `standingssync.add_syncedcharacter`
Can add sync manager | Add alliances and set the character for fetching their contacts. Should be limited to admins and leadership. These users also need the permission above to access the app. | `standingssync.add_syncmanager`

## Settings

You can change these settings by adding them to your `local.py`. All settings are optional.

Name | Description | Default
-- | -- | --
`STANDINGSSYNC_ADD_WAR_TARGETS` | Whether war targets are added to synced characters with a standing of -10. Each character needs a contact label with the name defined in `STANDINGSSYNC_WAR_TARGETS_LABEL_NAME`. Can be used together with `STANDINGSSYNC_REPLACE_CONTACTS`. | `False`
`STANDINGSSYNC_CHAR_MIN_STANDING` | Minimum standing with the alliance a character needs for sync. Set it to `0.0` to allow neutral characters. | `0.1`
`STANDINGSSYNC_REPLACE_CONTACTS` | Whether all contacts of synced characters are replaced with the alliance contacts. When turned off, alliance contacts are not synced. | `True`
`STANDINGSSYNC_SIDEBAR_WAR_BADGE_ENABLED` | Whether the sidebar shows the number of active and pending wars of a user as badge. | `True`
`STANDINGSSYNC_STORE_ESI_CONTACTS_ENABLED` | Whether contacts received from ESI are stored on disk. Only for debugging. | `False`
`STANDINGSSYNC_SYNC_TIMEOUT` | Minutes after which the sync of an alliance or character is shown as outdated. Should be longer than the interval of the regular sync. | `180`
`STANDINGSSYNC_WAR_TARGETS_INCLUDE_PENDING` | Whether war targets include the targets of pending wars. They have a standing of -5 until the war starts. Synced characters that belong to a target lose their sync when the war is declared, not only when it starts. Needs `STANDINGSSYNC_ADD_WAR_TARGETS`. | `False`
`STANDINGSSYNC_WAR_TARGETS_LABEL_NAME` | Name of the contact label for war targets. Not case sensitive. | `WAR TARGETS`

## Management Commands

Name | Description
-- | --
`standingssync_load_wars` | Loads all current wars from ESI in the background, e.g. after the installation

## Support & Contribution

For bugs and feature requests, please open an [issue](https://github.com/AllianceAuth-Apps/aa-standingssync/issues). For questions, join our [Discord](https://discord.gg/zmh52wnfvM) server.

Contributions are welcome! Please discuss your idea on Discord first.

## Credits

"EVE", "EVE Online", "CCP", and all related logos and images are trademarks or registered trademarks of CCP hf.
