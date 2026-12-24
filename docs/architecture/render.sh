#!/usr/bin/env bash
# Génère les SVG clair et sombre des schémas D2. Demande D2 0.7 : https://d2lang.com
# Usage : ./render.sh [container.d2 ...]
set -euo pipefail
cd "$(dirname "$0")"

schemas=("$@")
if [ $# -eq 0 ]; then
  for f in *.d2; do
    case "$f" in palette-*|style.d2) ;; *) schemas+=("$f") ;; esac
  done
fi

travail=$(mktemp -d)
trap 'rm -rf "$travail"' EXIT
for theme in light dark; do
  couleur=$(sed -n 's/^  texte: "\(.*\)"/\1/p' "palette-$theme.d2")
  discret=$(sed -n 's/^  discret: "\(.*\)"/\1/p' "palette-$theme.d2")
  mkdir -p "$travail/icons"
  for icone in icons/*.svg; do
    # Icônes de la couleur du texte. La marge les rend plus petites dans leur bloc
    sed "s/viewBox=\"0 0 24 24\"/viewBox=\"-6 -6 36 36\"/
         s/currentColor/$couleur/
         s/<svg role/<svg fill=\"$couleur\" role/" "$icone" > "$travail/$icone"
  done
  for schema in "${schemas[@]%.d2}"; do
    cat "palette-$theme.d2" style.d2 "$schema.d2" > "$travail/$schema.d2"
    d2 --elk-nodeNodeBetweenLayers 40 --elk-edgeNodeBetweenLayers 20 \
      --elk-padding "[top=28,left=28,bottom=44,right=28]" "$travail/$schema.d2" "$schema-$theme.svg"
    # Dans un bloc, seule la première ligne reste en gras
    police=$(grep -o 'd2-[0-9]*-font-regular' "$schema-$theme.svg" | head -1)
    sed -i "/text-bold/s/<tspan x=\"\([^\"]*\)\" dy=\"\([1-9][^\"]*\)\"/<tspan x=\"\1\" dy=\"\2\" style=\"font-family:$police;font-size:16px;fill:$discret\"/g" \
      "$schema-$theme.svg"
    chmod 644 "$schema-$theme.svg"
  done
done
