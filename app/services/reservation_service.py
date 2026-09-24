from datetime import datetime, timedelta
from typing import Any, Optional

from bson import ObjectId
from pymongo.database import Database


def _base_pipeline(owner_id: str) -> list[dict]:
    """
    Jointure réservations -> storages, filtrée pour ne garder que les
    réservations concernant les chambres froides de ce propriétaire.
    """
    return [
        {
            "$lookup": {
                "from": "storages",
                "localField": "storage",
                "foreignField": "_id",
                "as": "storageInfo",
            }
        },
        {"$unwind": "$storageInfo"},
        {"$match": {"storageInfo.owner": ObjectId(owner_id)}},
    ]


def _with_renter_name() -> list[dict]:
    """Ajoute le nom du locataire (utilisateur ayant fait la réservation)."""
    return [
        {
            "$lookup": {
                "from": "users",
                "localField": "user",
                "foreignField": "_id",
                "as": "userInfo",
            }
        },
        {"$unwind": {"path": "$userInfo", "preserveNullAndEmptyArrays": True}},
    ]


def get_reservation_status_counts(db: Database, owner_id: str) -> list[dict[str, Any]]:
    """Nombre de réservations par statut (EN_ATTENTE, APPROUVÉ, CONFIRMÉ...)."""
    pipeline = _base_pipeline(owner_id) + [
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
    ]
    results = db.reservations.aggregate(pipeline)
    return [{"status": r["_id"], "count": r["count"]} for r in results]


def list_reservations(
    db: Database, owner_id: str, status: Optional[str] = None, limit: int = 20
) -> list[dict[str, Any]]:
    """Liste détaillée des réservations, avec option de filtrer par statut."""
    pipeline = _base_pipeline(owner_id)
    if status:
        pipeline.append({"$match": {"status": status}})

    pipeline += _with_renter_name()
    pipeline += [
        {"$sort": {"createdAt": -1}},
        {"$limit": limit},
        {
            "$project": {
                "_id": 0,
                "reservationId": {"$toString": "$_id"},
                "storageName": "$storageInfo.name",
                "renterName": "$userInfo.name",
                "status": 1,
                "quantity": 1,
                "quantityUnit": 1,
                "reservedFrom": 1,
                "reservedTo": 1,
                "createdAt": 1,
            }
        },
    ]
    return list(db.reservations.aggregate(pipeline))


def get_reservations_ending_soon(
    db: Database, owner_id: str, days: int = 7
) -> list[dict[str, Any]]:
    """Réservations actives dont la date de fin arrive dans les N prochains jours."""
    now = datetime.utcnow()
    horizon = now + timedelta(days=days)

    pipeline = _base_pipeline(owner_id) + [
        {
            "$match": {
                "reservedTo": {"$gte": now, "$lte": horizon},
                "status": {"$in": ["CONFIRMÉ", "APPROUVÉ"]},
            }
        }
    ]
    pipeline += _with_renter_name()
    pipeline += [
        {"$sort": {"reservedTo": 1}},
        {
            "$project": {
                "_id": 0,
                "reservationId": {"$toString": "$_id"},
                "storageName": "$storageInfo.name",
                "renterName": "$userInfo.name",
                "reservedTo": 1,
                "quantity": 1,
                "quantityUnit": 1,
            }
        },
    ]
    return list(db.reservations.aggregate(pipeline))


def get_disputed_reservations(db: Database, owner_id: str) -> list[dict[str, Any]]:
    """Réservations ayant un litige actif (dispute.status != NONE)."""
    pipeline = _base_pipeline(owner_id) + [
        {"$match": {"dispute.status": {"$ne": "NONE"}}}
    ]
    pipeline += _with_renter_name()
    pipeline += [
        {
            "$project": {
                "_id": 0,
                "reservationId": {"$toString": "$_id"},
                "storageName": "$storageInfo.name",
                "renterName": "$userInfo.name",
                "status": 1,
                "disputeStatus": "$dispute.status",
            }
        }
    ]
    return list(db.reservations.aggregate(pipeline))


def get_recent_reservations(
    db: Database, owner_id: str, days: int = 7
) -> list[dict[str, Any]]:
    """Réservations créées dans les N derniers jours (ex: 'qui a réservé cette semaine')."""
    since = datetime.utcnow() - timedelta(days=days)

    pipeline = _base_pipeline(owner_id) + [{"$match": {"createdAt": {"$gte": since}}}]
    pipeline += _with_renter_name()
    pipeline += [
        {"$sort": {"createdAt": -1}},
        {
            "$project": {
                "_id": 0,
                "reservationId": {"$toString": "$_id"},
                "storageName": "$storageInfo.name",
                "renterName": "$userInfo.name",
                "status": 1,
                "quantity": 1,
                "quantityUnit": 1,
                "createdAt": 1,
            }
        },
    ]
    return list(db.reservations.aggregate(pipeline))