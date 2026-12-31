# Standings Sync

Alliance Auth app for cloning alliance standings and war targets to alts.

[![release](https://img.shields.io/pypi/v/aa-standingssync?label=release)](https://pypi.org/project/aa-standingssync/)
[![python](https://img.shields.io/pypi/pyversions/aa-standingssync)](https://pypi.org/project/aa-standingssync/)
[![django](https://img.shields.io/pypi/djversions/aa-standingssync?label=django)](https://pypi.org/project/aa-standingssync/)
[![CI/CD Pipeline](https://github.com/AllianceAuth-Apps/aa-standingssync/actions/workflows/ci-cd.yaml/badge.svg)](https://github.com/AllianceAuth-Apps/aa-standingssync/actions/workflows/ci-cd.yaml)
[![codecov](https://codecov.io/github/AllianceAuth-Apps/aa-standingssync/graph/badge.svg?token=DskwtnkOXR)](https://codecov.io/github/AllianceAuth-Apps/aa-standingssync)
[![license](https://img.shields.io/badge/license-MIT-green)](https://github.com/AllianceAuth-Apps/aa-standingssync#MIT-1-ov-file)
[![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit&logoColor=white)](https://github.com/pre-commit/pre-commit)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)
[![chat](https://img.shields.io/discord/790364535294132234)](https://discord.gg/zmh52wnfvM)

## Content

- [Features](#features)
- [Screenshot](#screenshot)
- [Installation](#installation)
- [Updating](#updating)
- [Settings](#settings)
- [Permissions](#permissions)
- [Admin Functions](#admin-functions)

## Features

The main purpose of this app is to enable non-alliance characters to have the same standings view of other pilots in game as their owner's characters in the alliance. This e.g. allows non-alliance scouts to correctly report blues and non-blues. Or JF pilots can see which other non-alliance characters on grid not blues and therefore a potential threat.

Here is an high level overview of the main features:

- Synchronize alliance contacts to non-alliance characters
- Synchronize war targets to non-alliance characters, optionally including the targets of pending wars
- Shows users the current wars of all their alliances and corporations
- Supports coalition usage with multiple alliances in the same Alliance Auth installation
- Users can sync their characters with any configured alliance they have a character in
- Automatically deactivates synchronization when a user ceases to be eligible (e.g. they no longer have a character in the alliance)
- Ability to filter which alliance contacts are synchronized to stay below the limit of 1024 personal contacts

## Screenshot

Here is a screenshot of the main screen.

![Main Screen](https://i.imgur.com/xGdoqsp.png)

## Installation

### Step 1 - Check Preconditions

Please make sure you meet all preconditions before proceeding:

1. Standings Sync is a plugin for [Alliance Auth](https://gitlab.com/allianceauth/allianceauth). If you don't have Alliance Auth running already, please install it first before proceeding. (see the official [AA installation guide](https://allianceauth.readthedocs.io/en/latest/installation/auth/allianceauth/) for details)

2. Standings Sync needs the app [django-eveuniverse](https://gitlab.com/ErikKalkoken/django-eveuniverse) to function. Please make sure it is installed, before continuing.

### Step 2 - Install app

Install into AA virtual environment with PIP install from PyPI:

```bash
pip install aa-standingssync
```

### Step 3 - Update Eve Online app

Update the Eve Online app used for authentication in your AA installation to include the following scopes:

```plain
esi-characters.read_contacts.v1
esi-characters.write_contacts.v1
esi-alliances.read_contacts.v1
```

### Step 4 - Configure AA settings

Configure your AA settings (`local.py`) as follows:

Add `'standingssync'` to `INSTALLED_APPS`

Add these lines add to bottom of your settings file:

```python
# settings for standingssync
CELERYBEAT_SCHEDULE["standingssync.run_regular_sync"] = {
    "task": "standingssync.tasks.run_regular_sync",
    "schedule": 7200,
}
```

Please also see the [settings](#settings) section for more configuration options. For example a setting is required to enable syncing war targets to characters.

### Step 5 - Finalize installation into AA

Run migrations & copy static files

```bash
python manage.py migrate
python manage.py collectstatic --noinput
```

Restart your supervisor services for AA

### Step 6 - Load wars

Load the current wars from ESI, so that they can be shown on the wars page:

```bash
python manage.py standingssync_load_wars
```

The wars are loaded in the background, which should take a few minutes. Alternatively you can start it on the admin site with the "Update now" button on the page for wars. If you skip this step the wars will be loaded with the next regular sync.

### Step 7 - Setup permissions

Now you can access Alliance Auth and setup permissions for your users. See section "Permissions" below for details.

### Step 8 - Add an alliance

Finally you need to add the alliance whose contacts / standings should be synced. Just click on "Add Alliance" and add the requested token for a character that is a member of that alliance. The app will use this character for fetching the alliance contacts. Note that only users with the appropriate permission will be able to see and use this function.

Once an alliance is added the app will immediately start fetching its contacts. Wait a minute and then reload the page to see the result.

To add more alliances repeat this step with a character from each alliance. To replace the character of an existing alliance repeat it with another character from the same alliance.

That's it. The Standing Sync app is fully installed and ready to be used.

## Updating

To update your existing installation of Standings Sync first enable your virtual environment.

Then run the following commands from your AA project directory (the one that contains `manage.py`).

```bash
pip install -U aa-standingssync
```

```bash
python manage.py migrate
```

```bash
python manage.py collectstatic --noinput
```

Finally restart your AA supervisor services.

If you have not synced wars before, you can load them right away with the following command. Otherwise they will be loaded with the next regular sync.

```bash
python manage.py standingssync_load_wars
```

## Settings

Here is a list of available settings for this app. They can be configured by adding them to your AA settings file (`local.py`). If they are not set the defaults are used.

Name|Description|Default
--|--|--
`STANDINGSSYNC_ADD_WAR_TARGETS`|When enabled the app will add or set war targets with standing = -10 to synced characters. Note that for this to work a character also needs to have created a custom label with the correct name. This feature can be used together with `STANDINGSSYNC_REPLACE_CONTACTS`. See also `STANDINGSSYNC_WAR_TARGETS_LABEL_NAME`. Wars are always updated and shown on the wars page, independent of this setting.|`False`
`STANDINGSSYNC_CHAR_MIN_STANDING`|Minimum standing a character needs to have in order to get alliance contacts. Any char with a standing smaller than this value will be rejected. Set to `0.0` if you want to allow neutral alts to sync.|`0.1`
`STANDINGSSYNC_REPLACE_CONTACTS`|When enabled the app will replace all contacts of synced characters with alliance contacts. When not enabled the app will not sync alliance contacts. This feature can be used together with `STANDINGSSYNC_ADD_WAR_TARGETS`.|`True`
`STANDINGSSYNC_SIDEBAR_WAR_BADGE_ENABLED`|Whether to show the number of active and pending wars of a user as badge in the sidebar.|`True`
`STANDINGSSYNC_STORE_ESI_CONTACTS_ENABLED`|Wether to store contacts received from ESI to disk. This is for debugging.|`False`
`STANDINGSSYNC_SYNC_TIMEOUT`|Duration in minutes after which a delayed sync for managers and characters is reported as down. This value should be aligned with the frequency of the sync task.|`180`
`STANDINGSSYNC_WAR_TARGETS_INCLUDE_PENDING`|Whether war targets also include the targets of pending wars. These are added with standing = -5 instead of -10 and are updated to -10 once the war has started. Note that synced characters belonging to a target will lose their sync when the war is declared and not only when it starts. Only has an effect when `STANDINGSSYNC_ADD_WAR_TARGETS` is enabled.|`False`
`STANDINGSSYNC_WAR_TARGETS_LABEL_NAME`|Name of EVE contact label for war targets. Needs to be created by the user for each synced character. Required to ensure that war targets are deleted once they become invalid. Not case sensitive.|`WAR TARGETS`

## Permissions

This app only uses two permission. One for enabling this app for users and one for enabling users to add alliances for syncing.

Name | Purpose | Code
-- | -- | --
Can add synced character | Enabling the app for a user. This permission should be enabled for everyone who is allowed to use the app (e.g. Member state) | `add_syncedcharacter`
Can add alliance manager | Enables adding alliances for syncing by setting the character for fetching alliance contacts. This should be limited to users with admins / leadership privileges. | `add_syncmanager`

## Admin functions

Admins will find a "Standings Sync" section on the admin page. This section provides the following features:

- See a list of all setup alliances with their sync status

- See a list of all enabled characters with their current sync status

- Manually remove characters / alliances from sync

- Manually start the sync process for characters / alliances

> [!NOTE]
> When sync ends for a character, its synced contacts stay on the character. Users can remove them manually.
