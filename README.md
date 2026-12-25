# Lurker for Home Assistant

Lurker is a Mac app that watches a room through the camera while you are away. This
integration brings its alerts to the Home Assistant app on your phone, and raises an
alarm when the Mac goes quiet.

<!-- ha-marketplace:exclude-start -->
[![Open this repository in your Home Assistant Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=dn5qMDW3&repository=ha-lurker&category=integration)
<!-- ha-marketplace:exclude-end -->

The Mac app is not public yet. Without it, this integration does nothing.

It only receives. It cannot arm or disarm Lurker, so somebody who gets into your
Home Assistant cannot switch your camera off.

## What you get

- **Alerts with the picture.** A person, a closing lid, a problem and test alerts
  are heard on an iPhone even when it is on silent. Everything else is quieter.
- **An alarm for silence.** An armed Lurker checks in every 30 seconds. When it has
  not been heard for 150 seconds, you are told once. This also works when Home
  Assistant was restarted in the meantime. The 150 seconds then start again.
- **A device page** with the state (off, watching, someone is there, silent), the
  last picture, the last alert and when Lurker was last heard. The last alert is
  an event entity you can use in your own automations.

## Requirements

- Home Assistant 2026.12.3 or newer
- An external address that starts with `https://`, entered under Settings > System >
  Network. An address that comes only from Home Assistant Link (formerly Cloud) is
  not used.
- The Home Assistant app on at least one iPhone, with notifications and critical
  alerts allowed
- Lurker on a Mac
- A GitHub account. The Marketplace needs it to add a repository from a link.

## Setting it up

1. In Home Assistant, sign in as an administrator, open Settings > **Marketplace**,
   accept the warning and choose **Add from link**. The link is
   `https://github.com/dn5qMDW3/ha-lurker`. If it asks for a GitHub connection,
   follow the steps it shows and add the link again.
2. Open **Lurker** in the list and choose **Install**. The setup opens by itself.
   If not: Settings > Devices & services > Add integration > **Lurker**. Name the
   camera and choose the phones. Only an update needs a restart.
3. Copy the setup code, paste it into Lurker's settings on the Mac and save.
4. Send a test alert from there.

A second Mac is a second entry with its own code.

## The setup code is a secret

Whoever has it can send you false alerts, can end the alarm for silence, and can
use up the 2 GB that all pictures together may take. It cannot switch anything
else. To make it worthless, for example after a theft, open the entry's menu, choose
**Reconfigure** and make a new code, or delete the entry. Otherwise disarm Lurker before you make a new code. An armed Lurker with the old
code can no longer check in, so you would be told that it went silent.

If something like Cloudflare Access protects your address, enter its client ID and
secret in Lurker too. This integration does not know them.

## Good to know

- Lurker counts an alert as delivered when Home Assistant has handed it to at least
  one phone's notification action. Home Assistant does not say whether Apple then
  delivered it, only its log does.
- Pictures are saved in the folder `camsec` of your media folder and deleted after
  30 days. With several media folders, it is the one called `local`, or else the
  first. Other files there are never touched. Alerts beyond 2 GB come without a
  picture. Pictures stay when you remove the integration.
- "Last heard" is updated every 5 minutes while all is well, to spare your
  database. It is exact once Lurker is off or silent. Only after a power cut at Home
  Assistant can it be up to 5 minutes too early.
- A repeated alert notifies once, unless Home Assistant was restarted or this
  camera's settings were changed in between.

## Development

The tests run in a container with the real Home Assistant:

```
docker compose run --rm test
```
