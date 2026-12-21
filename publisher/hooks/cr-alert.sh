#!/bin/sh
# GridTracker2 call roster hook (Linux/macOS).
# Copy into GridTracker2's "Call Roster Scripts" folder, make it executable
# (chmod 755 cr-alert.sh), and edit the two lines below: the path to the
# virtualenv you installed gridtracker-publish into, and your MQTT broker.
# GridTracker runs this in that folder, so cr-alert.json is in the current directory.
exec "$HOME/.venvs/gridtracker/bin/gridtracker-publish" \
    --host 192.168.1.10 "$@"
