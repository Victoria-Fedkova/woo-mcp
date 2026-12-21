#!/usr/bin/env bash
# Starts a local WooCommerce store in Docker, fills it with demo data and
# prints the WOO_* settings to connect the MCP server to it.
#
#   ./dev/setup-store.sh            # http://localhost:8080
#   WOO_PORT=8888 ./dev/setup-store.sh
#   docker compose -f dev/docker-compose.yml down -v   # remove everything
set -euo pipefail

cd "$(dirname "$0")"
PORT="${WOO_PORT:-8080}"
URL="http://localhost:${PORT}"
compose() { docker compose -f docker-compose.yml "$@"; }
# WooCommerce needs more than the default 128 MB when seeding.
wp() { compose run --rm -T cli php -d memory_limit=512M /usr/local/bin/wp "$@"; }

mkdir -p .cache
if [ ! -f .cache/woocommerce.zip ]; then
  echo "Downloading WooCommerce..."
  curl -fsSL -o .cache/woocommerce.zip https://github.com/woocommerce/woocommerce/releases/latest/download/woocommerce.zip
fi
# Export the demo dataset with the project's Python (needs `pip install -e .` first).
PYTHON="${PYTHON:-$( [ -x ../.venv/bin/python ] && echo ../.venv/bin/python || echo python3 )}"
"$PYTHON" -m woo_mcp.demo > .cache/demo-data.json

echo "Starting containers..."
compose up -d --wait db wordpress
for _ in $(seq 1 30); do
  curl -fs -o /dev/null "$URL/wp-includes/images/blank.gif" && break
  sleep 2
done

if ! wp core is-installed 2>/dev/null; then
  wp core install --url="$URL" --title="Demo Coffee Co." --admin_user=admin \
    --admin_password=admin --admin_email=admin@example.com --skip-email
fi
wp rewrite structure '/%postname%/' --hard
wp plugin install /dev-tools/.cache/woocommerce.zip --activate --force >/dev/null
wp option update woocommerce_currency USD >/dev/null
wp option update woocommerce_store_address "1 Demo Street" >/dev/null
wp option update woocommerce_coming_soon no >/dev/null

if [ "$(wp wc product list --user=admin --format=count 2>/dev/null || echo 0)" = "0" ]; then
  echo "Seeding demo products and orders..."
  wp eval-file /dev-tools/seed.php /dev-tools/.cache/demo-data.json
fi

echo "Creating a read/write API key..."
KEYS=$(wp eval '
  $key = "ck_" . wc_rand_hash(); $secret = "cs_" . wc_rand_hash();
  global $wpdb;
  $wpdb->insert($wpdb->prefix . "woocommerce_api_keys", array(
    "user_id" => 1, "description" => "woo-mcp dev " . gmdate("Y-m-d H:i"), "permissions" => "read_write",
    "consumer_key" => wc_api_hash($key), "consumer_secret" => $secret, "truncated_key" => substr($key, -7)));
  echo $key . " " . $secret;')
read -r CK CS <<<"$KEYS"

cat <<EOF

Store is ready: $URL  (admin / admin at $URL/wp-admin)

Put these in .env (or your MCP client config):
WOO_URL=$URL
WOO_CONSUMER_KEY=$CK
WOO_CONSUMER_SECRET=$CS
EOF
