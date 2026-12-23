test "$(id -u)" = 65534
test ! -w .
test ! -e "$HOME/product"
echo BASE > "$HOME/product"
