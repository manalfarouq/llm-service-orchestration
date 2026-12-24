"""Ce que les outils ont réellement renvoyé pendant une demande.

Une proposition du LLM n'est acceptée que si elle s'appuie sur ces résultats : un produit cité par un
service, et un remplaçant trouvé pour CE produit. Un identifiant inventé est refusé avant d'atteindre
le responsable.
"""

from typing import Any


class Evidence:
    def __init__(self) -> None:
        self._products: dict[str, str | None] = {}   # produit -> catégorie, si elle est connue
        self._suppliers: dict[str, str | None] = {}  # produit fournisseur trouvé par recherche -> catégorie
        self._candidates: dict[str, set[str]] = {}   # produit -> remplaçants proposés pour lui

    def add(self, tool: str, result: Any) -> None:
        """Retient les identifiants d'un résultat d'outil réussi."""
        if not isinstance(result, dict):
            return
        if tool == "find_replacements":
            for answer in result.get("results", [result]):
                self._add_product(answer)
                found = {c.get("supplier_product_id") for c in answer.get("candidates", [])}
                self._candidates.setdefault(answer.get("product_id"), set()).update(found)
            return
        self._add_product(result)
        for rows in result.values():
            for row in rows if isinstance(rows, list) else []:
                if isinstance(row, dict):
                    self._add_product(row)
                    if "supplier_product_id" in row:
                        self._suppliers[row["supplier_product_id"]] = row.get("category")

    def _add_product(self, row: dict) -> None:
        product_id = row.get("product_id")
        if product_id:
            self._products[product_id] = row.get("category") or self._products.get(product_id)

    def problem(self, product_id: str, replacement_id: str | None) -> str | None:
        """Raison de refuser la proposition, ou None si elle s'appuie sur les résultats."""
        if product_id not in self._products:
            return (f"produit {product_id} absent des résultats de cette demande : "
                    "consulter ses ventes ou son stock avant de proposer une décision")
        if replacement_id is None or replacement_id in self._candidates.get(product_id, ()):
            return None
        category = self._products[product_id]
        if category is not None and self._suppliers.get(replacement_id) == category:
            return None  # trouvé par une recherche fournisseurs, dans la même catégorie
        return (f"remplaçant {replacement_id} non trouvé pour {product_id} : "
                "appeler find_replacements et choisir un de ses candidats")
