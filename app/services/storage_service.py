from typing import Any, Optional

from bson import ObjectId
from pymongo.database import Database


MAX_LIST_ROWS = 50  # plafond de lignes renvoyées au modèle (économie de tokens)


def _owner_filter(owner_id: str) -> dict:
    return {"owner": ObjectId(owner_id)}


def count_storages(db: Database, owner_id: str) -> int:
    """Combien de chambres froides possède ce propriétaire."""
    return db.storages.count_documents(_owner_filter(owner_id))


def list_storages(db: Database, owner_id: str) -> list[dict]:
    """Liste détaillée de toutes les chambres froides du propriétaire."""
    cursor = db.storages.find(
        _owner_filter(owner_id),
        {
            "name": 1,
            "storageType": 1,
            "location": 1,
            "capacity": 1,
            "capacityUnit": 1,
            "reservedCapacity": 1,
            "costPerKgPerDay": 1,
            "isAvailable": 1,
            "acceptedProducts": 1,
        },
    ).limit(MAX_LIST_ROWS)
    results = []
    for doc in cursor:
        doc["_id"] = str(doc["_id"])
        results.append(doc)
        print(f"Here are the results:{results}")
    return results


def capacity_summary(db: Database, owner_id: str) -> dict[str, Any]:
    """
    Capacité totale, capacité réservée et capacité disponible,
    agrégées sur toutes les chambres froides du propriétaire.
    """
    pipeline = [
        {"$match": _owner_filter(owner_id)},
        {
            "$group": {
                "_id": None,
                "totalCapacity": {"$sum": "$capacity"},
                "totalReserved": {"$sum": "$reservedCapacity"},
                "count": {"$sum": 1},
            }
        },
    ]
    result = list(db.storages.aggregate(pipeline))
    if not result:
        return {"totalCapacity": 0, "totalReserved": 0, "totalAvailable": 0, "count": 0}

    row = result[0]
    total_capacity = row.get("totalCapacity", 0)
    total_reserved = row.get("totalReserved", 0)
    return {
        "totalCapacity": total_capacity,
        "totalReserved": total_reserved,
        "totalAvailable": total_capacity - total_reserved,
        "count": row.get("count", 0),
    }


def occupancy_rates(db: Database, owner_id: str) -> list[dict[str, Any]]:
    """Taux de remplissage (%) de chaque chambre froide du propriétaire."""
    cursor = db.storages.find(
        _owner_filter(owner_id),
        {"name": 1, "capacity": 1, "reservedCapacity": 1, "capacityUnit": 1},
    )
    results = []
    for doc in cursor:
        capacity = doc.get("capacity", 0) or 0
        reserved = doc.get("reservedCapacity", 0) or 0
        rate = round((reserved / capacity) * 100, 1) if capacity > 0 else 0.0
        results.append(
            {
                "storageId": str(doc["_id"]),
                "name": doc.get("name"),
                "capacity": capacity,
                "reservedCapacity": reserved,
                "capacityUnit": doc.get("capacityUnit"),
                "occupancyRate": rate,
            }
        )
    return results


def accepted_products(
    db: Database, owner_id: str, storage_name: Optional[str] = None
) -> list[dict[str, Any]]:
    """
    Produits acceptés par chambre froide.
    Si storage_name est fourni, filtre sur ce nom (insensible à la casse).
    """
    query = _owner_filter(owner_id)
    if storage_name:
        query["name"] = {"$regex": storage_name, "$options": "i"}

    cursor = db.storages.find(query, {"name": 1, "acceptedProducts": 1})
    return [
        {"name": doc.get("name"), "acceptedProducts": doc.get("acceptedProducts", [])}
        for doc in cursor
    ]


def available_storages(db: Database, owner_id: str) -> list[dict[str, Any]]:
    """Chambres froides encore disponibles (isAvailable = true et capacité restante > 0)."""
    cursor = db.storages.find(
        {**_owner_filter(owner_id), "isAvailable": True},
        {"name": 1, "capacity": 1, "reservedCapacity": 1, "capacityUnit": 1},
    )
    results = []
    for doc in cursor:
        capacity = doc.get("capacity", 0) or 0
        reserved = doc.get("reservedCapacity", 0) or 0
        remaining = capacity - reserved
        if remaining > 0:
            results.append(
                {
                    "storageId": str(doc["_id"]),
                    "name": doc.get("name"),
                    "remainingCapacity": remaining,
                    "capacityUnit": doc.get("capacityUnit"),
                }
            )
    return results