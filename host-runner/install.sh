#!/usr/bin/env bash
# One-time install of Ithaca's host runner. Run ON THE HOST (not inside Ithaca), from this folder:
#
#   sudo ./install.sh            # runs jobs as the user who called sudo (must be in the docker group)
#
# It makes <projects>/.ithaca-host/{requests,results} (the folder Ithaca already sees) and two systemd
# units: a path unit that notices a request, and a oneshot service that runs it. Uninstall with
#   sudo systemctl disable --now ithaca-host-runner.path && sudo rm /etc/systemd/system/ithaca-host-runner.*
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run with sudo: sudo $0" >&2; exit 1; }
if [ -e /.dockerenv ] || [ -n "${ITHACA_STATUS_URL+x}${ITHACA_EVENTS_URL+x}" ]; then
  echo "This looks like it's inside a container. Run it on the host itself." >&2; exit 1
fi
user="${SUDO_USER:-}"
[ -n "$user" ] && [ "$user" != root ] || { echo "Run it with sudo from your own account, not as root." >&2; exit 1; }
id -nG "$user" | tr ' ' '\n' | grep -qx docker || { echo "$user isn't in the docker group, so it can't rebuild containers." >&2; exit 1; }

here="$(cd "$(dirname "$0")" && pwd)"
projects="$(dirname "$(dirname "$here")")"        # the folder that holds the ithaca checkout
shared="$projects/.ithaca-host"
install -d -o "$user" -g "$(id -gn "$user")" -m 700 "$shared" "$shared/requests" "$shared/results"
install -m 755 "$here/ith-host-runner" /usr/local/bin/ith-host-runner

cat > /etc/systemd/system/ithaca-host-runner.service <<UNIT
[Unit]
Description=Ithaca host runner: run a job an Ithaca session asked for
After=docker.service

[Service]
Type=oneshot
User=$user
Environment=ITHACA_HOST_DIR=$shared
ExecStart=/usr/local/bin/ith-host-runner
TimeoutStartSec=6h
NoNewPrivileges=yes
# Long jobs (training, the agent fixing infrastructure) carry on in the background after the runner moves on.
KillMode=process
UNIT

cat > /etc/systemd/system/ithaca-host-runner.path <<UNIT
[Unit]
Description=Watch for job requests from Ithaca sessions

[Path]
DirectoryNotEmpty=$shared/requests
Unit=ithaca-host-runner.service

[Install]
WantedBy=paths.target
UNIT

# Nightly: ask the runner to retrain Vera's wake word (it publishes only a better model).
cat > /etc/systemd/system/ithaca-nightly-wakeword.service <<UNIT
[Unit]
Description=Ask the Ithaca host runner to retrain Vera's wake word

[Service]
Type=oneshot
User=$user
ExecStart=/bin/sh -c 'id=\$(date +%%Y%%m%%d-%%H%%M%%S)-nightly; printf "{\\"id\\": \\"%%s\\", \\"job\\": \\"train-wakeword\\"}" "\$id" > "$shared/requests/.\$id.tmp" && mv "$shared/requests/.\$id.tmp" "$shared/requests/\$id.json"'
UNIT

cat > /etc/systemd/system/ithaca-nightly-wakeword.timer <<UNIT
[Unit]
Description=Retrain Vera's wake word every night

[Timer]
OnCalendar=*-*-* 03:30
Persistent=true

[Install]
WantedBy=timers.target
UNIT

systemctl daemon-reload
systemctl enable --now ithaca-host-runner.path
systemctl enable --now ithaca-nightly-wakeword.timer
echo "Installed. Ithaca sessions can now run:  ith-host status | merge-cc-worktree | deploy-command-center | build-vera-app | train-wakeword | setup-ithaca-voice | deploy-ithaca | command-center-logs"
echo "Shared folder: $shared   (jobs run as $user)"
