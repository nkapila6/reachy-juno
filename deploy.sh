#!/bin/bash
# Copy Juno to the robot, install deps there, and optionally run it.
#   ./deploy.sh        sync code and install deps
#   ./deploy.sh run    same, then run Juno on the robot (Ctrl+C stops it and puts the robot to sleep)
# Secrets live only on the robot in <dir>/juno.env, made once by hand and never synced.
set -euo pipefail

ROBOT="${ROBOT:-pollen@reachy-mini.local}"
DIR="${ROBOT_DIR:-juno}"
UV="${ROBOT_UV:-/opt/uv/uv}"  # where uv lives on the robot, same as the 11labs deploy

cd "$(dirname "$0")"

echo "=== syncing code to $ROBOT:$DIR ==="
rsync -az \
	--exclude .git --exclude .venv --exclude __pycache__ --exclude .ruff_cache \
	--exclude explained --exclude '.env*' --exclude juno.env --exclude .DS_Store \
	./ "$ROBOT:$DIR/"

echo "=== installing deps on the robot ==="
ssh "$ROBOT" "cd $DIR && $UV sync --no-dev"

if ! ssh "$ROBOT" "test -f $DIR/juno.env"; then
	echo "!! $DIR/juno.env is missing on the robot. Make it once:"
	echo "   ssh $ROBOT 'cat > $DIR/juno.env'   then paste these lines and press Ctrl+D:"
	echo "   OPENROUTER_API_KEY=..."
	echo "   JUNO_CONTROL_KEY=..."
	echo "   PINCHTAB_URL=http://<laptop tailscale ip>:9867"
	echo "   PINCHTAB_TOKEN=..."
	exit 1
fi

if [ "${1:-}" = "run" ]; then
	shift
	cmd=$(printf '%q ' "${@:-juno}")  # quoted so lines like "I'm Juno" survive the ssh hop
	echo "=== speaker volume to max ==="
	ssh "$ROBOT" "amixer -c 0 cset numid=5 60,60 >/dev/null 2>&1 || true"
	echo "=== running $cmd on the robot (Ctrl+C to stop) ==="
	# [.] keeps pkill from matching this very ssh command
	ssh -t "$ROBOT" "cd $DIR && pkill -f '[.]venv/bin/juno' || true; set -a && . ./juno.env && set +a && exec $UV run $cmd"
fi
