from typing import Any, Optional

from bson import ObjectId
from pymongo.database import Database


def list_available_storages(
    db: Database,
    farmer_id: str = None,
    region: Optional[str] = None,
    product: Optional[str] = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """
    Chambres froides disponibles à la location sur toute la plateforme
    (capacité restante > 0), avec filtres optionnels par région et par
    produit accepté.
    """
    match: dict[str, Any] = {"isAvailable": True}
    if region:
        match["address.region"] = {"$regex": region, "$options": "i"}
    if product:
        match["acceptedProducts"] = {"$regex": product, "$options": "i"}

    pipeline = [
        {"$match": match},
        {
            "$addFields": {
                "remainingCapacity": {"$subtract": ["$capacity", "$reservedCapacity"]}
            }
        },
        {"$match": {"remainingCapacity": {"$gt": 0}}},
        {"$sort": {"remainingCapacity": -1}},
        {"$limit": limit},
        {
            "$project": {
                "_id": 0,
                "storageId": {"$toString": "$_id"},
                "name": 1,
                "storageType": 1,
                "region": "$address.region",
                "city": "$address.city",
                "remainingCapacity": 1,
                "capacityUnit": 1,
                "costPerKgPerDay": 1,
                "acceptedProducts": 1,
            }
        },
    ]
    return list(db.storages.aggregate(pipeline))


def list_my_reservations(
    db: Database, farmer_id: str, status: Optional[str] = None, limit: int = 20
) -> list[dict[str, Any]]:
    """Réservations faites par cet agriculteur (les chambres froides qu'il a louées)."""
    match: dict[str, Any] = {"user": ObjectId(farmer_id)}
    if status:
        match["status"] = status

    pipeline = [
        {"$match": match},
        {
            "$lookup": {
                "from": "storages",
                "localField": "storage",
                "foreignField": "_id",
                "as": "storageInfo",
            }
        },
        {"$unwind": "$storageInfo"},
        {"$sort": {"createdAt": -1}},
        {"$limit": limit},
        {
            "$project": {
                "_id": 0,
                "reservationId": {"$toString": "$_id"},
                "storageName": "$storageInfo.name",
                "city": "$storageInfo.address.city",
                "region": "$storageInfo.address.region",
                "fullLocation": "$storageInfo.location",
                "status": 1,
                "quantity": 1,
                "quantityUnit": 1,
                "reservedFrom": 1,
                "reservedTo": 1,
                "needsTransport": 1,
                "transportStatus": 1,
            }
        },
    ]
    return list(db.reservations.aggregate(pipeline))


def list_available_transporters(
    db: Database,
    farmer_id: str = None,
    region: Optional[str] = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """
    Transporteurs actifs et disponibles, avec filtre optionnel par région
    (localisation ou zone de service).
    """
    match: dict[str, Any] = {
        "roles": "TRANSPORTEUR",
        "isAvailableForTransport": True,
        "isActive": True,
    }
    if region:
        match["$or"] = [
            {"location": {"$regex": region, "$options": "i"}},
            {"serviceZones": {"$regex": region, "$options": "i"}},
        ]

    cursor = db.users.find(
        match,
        {
            "_id": 0,
            "name": 1,
            "phone": 1,
            "location": 1,
            "serviceZones": 1,
        },
    ).limit(limit)
    return list(cursor)