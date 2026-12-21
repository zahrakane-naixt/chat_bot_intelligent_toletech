from typing import Any, Optional

from bson import ObjectId
from pymongo.database import Database


def get_agent_region(db: Database, agent_id: str) -> Optional[str]:
    """Retourne la région assignée à cet agent, ou None si non trouvée."""
    user = db.users.find_one({"_id": ObjectId(agent_id)})
    if user is None:
        return None
    return user.get("assignedRegion")


def count_storages_in_region(db: Database, agent_id: str) -> dict[str, Any]:
    """Nombre de chambres froides situées dans la région de l'agent."""
    region = get_agent_region(db, agent_id)
    if not region:
        return {"region": None, "count": 0}

    count = db.storages.count_documents({"address.region": region})
    return {"region": region, "count": count}


def list_storages_in_region(db: Database, agent_id: str) -> list[dict[str, Any]]:
    """Liste des chambres froides situées dans la région de l'agent."""
    region = get_agent_region(db, agent_id)
    if not region:
        return []

    cursor = db.storages.find(
        {"address.region": region},
        {
            "name": 1,
            "storageType": 1,
            "capacity": 1,
            "capacityUnit": 1,
            "reservedCapacity": 1,
            "isAvailable": 1,
        },
    ).limit(50)  # plafond de lignes renvoyées au modèle (économie de tokens)
    results = []
    for doc in cursor:
        doc["_id"] = str(doc["_id"])
        results.append(doc)
    return results


def get_reservation_status_counts_in_region(
    db: Database, agent_id: str
) -> list[dict[str, Any]]:
    """Réservations regroupées par statut, pour la région de l'agent."""
    region = get_agent_region(db, agent_id)
    if not region:
        return []

    pipeline = [
        {
            "$lookup": {
                "from": "storages",
                "localField": "storage",
                "foreignField": "_id",
                "as": "storageInfo",
            }
        },
        {"$unwind": "$storageInfo"},
        {"$match": {"storageInfo.address.region": region}},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
    ]
    results = db.reservations.aggregate(pipeline)
    return [{"status": r["_id"], "count": r["count"]} for r in results]


def list_pending_reservations_in_region(
    db: Database, agent_id: str, limit: int = 20
) -> list[dict[str, Any]]:
    """Réservations en attente de validation dans la région de l'agent."""
    region = get_agent_region(db, agent_id)
    if not region:
        return []

    pipeline = [
        {
            "$lookup": {
                "from": "storages",
                "localField": "storage",
                "foreignField": "_id",
                "as": "storageInfo",
            }
        },
        {"$unwind": "$storageInfo"},
        {
            "$match": {
                "storageInfo.address.region": region,
                "status": "EN_ATTENTE",
            }
        },
        {
            "$lookup": {
                "from": "users",
                "localField": "user",
                "foreignField": "_id",
                "as": "userInfo",
            }
        },
        {"$unwind": {"path": "$userInfo", "preserveNullAndEmptyArrays": True}},
        {"$sort": {"createdAt": -1}},
        {"$limit": limit},
        {
            "$project": {
                "_id": 0,
                "reservationId": {"$toString": "$_id"},
                "storageName": "$storageInfo.name",
                "renterName": "$userInfo.name",
                "quantity": 1,
                "quantityUnit": 1,
                "createdAt": 1,
            }
        },
    ]
    return list(db.reservations.aggregate(pipeline))


def list_disputed_reservations_in_region(
    db: Database, agent_id: str
) -> list[dict[str, Any]]:
    """Réservations en litige actif dans la région de l'agent."""
    region = get_agent_region(db, agent_id)
    if not region:
        return []

    pipeline = [
        {
            "$lookup": {
                "from": "storages",
                "localField": "storage",
                "foreignField": "_id",
                "as": "storageInfo",
            }
        },
        {"$unwind": "$storageInfo"},
        {
            "$match": {
                "storageInfo.address.region": region,
                "dispute.status": {"$ne": "NONE"},
            }
        },
        {
            "$lookup": {
                "from": "users",
                "localField": "user",
                "foreignField": "_id",
                "as": "userInfo",
            }
        },
        {"$unwind": {"path": "$userInfo", "preserveNullAndEmptyArrays": True}},
        {
            "$project": {
                "_id": 0,
                "reservationId": {"$toString": "$_id"},
                "storageName": "$storageInfo.name",
                "renterName": "$userInfo.name",
                "status": 1,
                "disputeStatus": "$dispute.status",
            }
        },
        {"$limit": 50},
    ]
    return list(db.reservations.aggregate(pipeline))