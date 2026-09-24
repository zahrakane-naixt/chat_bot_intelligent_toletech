import os
import json
from datetime import datetime
from pymongo import MongoClient
from bson import ObjectId


# --- Connexion MongoDB ---
client = MongoClient(os.getenv("MONGO_URI"))
db = client[os.getenv("MONGO_DB", "agri_platform")]


# --- Sérialisation BSON → JSON ---
def serialize(doc):
    if isinstance(doc, list):
        return [serialize(d) for d in doc]
    if isinstance(doc, dict):
        return {k: serialize(v) for k, v in doc.items()}
    if isinstance(doc, ObjectId):
        return str(doc)
    if isinstance(doc, datetime):
        return doc.strftime("%d/%m/%Y")
    return doc


# --- Exécution des outils ---
def execute_tool(name: str, input: dict) -> str:
    try:
        # ---- STOCKAGES ----
        if name == "rechercher_stockages_disponibles":
            query = {"isAvailable": True}

            if input.get("ville"):
                query["address.city"] = {"$regex": input["ville"], "$options": "i"}

            if input.get("region"):
                query["address.region"] = {"$regex": input["region"], "$options": "i"}

            if input.get("type_stockage"):
                query["storageType"] = input["type_stockage"].upper()

            if input.get("capacite_min"):
                query["capacity"] = {"$gte": input["capacite_min"]}

            if input.get("produit"):
                query["$or"] = [
                    {"productType": {"$regex": input["produit"], "$options": "i"}},
                    {"acceptedProducts": {"$elemMatch": {"$regex": input["produit"], "$options": "i"}}}
                ]

            # Calcul capacité réellement disponible
            pipeline = [
                {"$match": query},
                {
                    "$addFields": {
                        "capaciteDisponible": {"$subtract": ["$capacity", {"$ifNull": ["$reservedCapacity", 0]}]}
                    }
                },
                {
                    "$project": {
                        "password": 0, "__v": 0, "photos": 0,
                        "gpsCoordinates": 0, "createdAt": 0, "updatedAt": 0
                    }
                }
            ]

            results = list(db["storages"].aggregate(pipeline))

            # Enrichir avec le nom du propriétaire
            for r in results:
                owner = db["users"].find_one(
                    {"_id": ObjectId(str(r["owner"]))},
                    {"name": 1, "phone": 1, "companyName": 1}
                )
                if owner:
                    r["proprietaire"] = serialize(owner)
                r.pop("owner", None)
                r.pop("createdBy", None)

            return json.dumps(serialize(results), ensure_ascii=False)

        # ---- DÉTAIL D'UN STOCKAGE ----
        elif name == "detail_stockage":
            storage = db["storages"].find_one(
                {"_id": ObjectId(input["storage_id"])},
                {"__v": 0, "photos": 0, "gpsCoordinates": 0}
            )
            if not storage:
                return json.dumps({"erreur": "Stockage non trouvé"})

            # Ajouter infos propriétaire
            owner = db["users"].find_one(
                {"_id": storage["owner"]},
                {"name": 1, "phone": 1, "companyName": 1, "email": 1}
            )
            if owner:
                storage["proprietaire"] = owner
            storage.pop("owner", None)
            storage.pop("createdBy", None)

            # Réservations en cours
            reservations_actives = db["reservations"].count_documents({
                "storage": storage["_id"],
                "status": {"$in": ["EN_ATTENTE", "APPROUVÉ", "CONFIRMÉ"]}
            })
            storage["reservations_actives"] = reservations_actives

            return json.dumps(serialize(storage), ensure_ascii=False)

        # ---- TRANSPORTEURS ----
        elif name == "rechercher_transporteurs_disponibles":
            query = {
                "roles": "TRANSPORTEUR",
                "isAvailableForTransport": True,
                "isActive": True,
                "isVerified": True
            }

            if input.get("zone"):
                query["$or"] = [
                    {"location": {"$regex": input["zone"], "$options": "i"}},
                    {"serviceZones": {"$elemMatch": {"$regex": input["zone"], "$options": "i"}}}
                ]

            if input.get("type_vehicule"):
                query["vehicleType"] = {"$regex": input["type_vehicule"], "$options": "i"}

            if input.get("capacite_min"):
                query["vehicleCapacity"] = {"$gte": input["capacite_min"]}

            results = list(db["users"].find(
                query,
                {
                    "name": 1, "phone": 1, "location": 1,
                    "vehicleType": 1, "vehicleCapacity": 1, "vehiclePlate": 1,
                    "transportRate": 1, "transportPricing": 1,
                    "serviceZones": 1, "isAvailableForTransport": 1
                }
            ))

            return json.dumps(serialize(results), ensure_ascii=False)

        # ---- DISPONIBILITÉ D'UN STOCKAGE SUR UNE PÉRIODE ----
        elif name == "verifier_disponibilite_stockage":
            storage = db["storages"].find_one({"_id": ObjectId(input["storage_id"])})
            if not storage:
                return json.dumps({"erreur": "Stockage non trouvé"})

            date_debut = datetime.strptime(input["date_debut"], "%Y-%m-%d")
            date_fin = datetime.strptime(input["date_fin"], "%Y-%m-%d")

            # Vérifier que la période demandée est dans la plage de disponibilité
            if date_debut < storage.get("availableFrom", datetime.min):
                return json.dumps({
                    "disponible": False,
                    "raison": f"Le stockage n'est disponible qu'à partir du {storage['availableFrom'].strftime('%d/%m/%Y')}"
                })
            if date_fin > storage.get("availableTo", datetime.max):
                return json.dumps({
                    "disponible": False,
                    "raison": f"Le stockage n'est disponible que jusqu'au {storage['availableTo'].strftime('%d/%m/%Y')}"
                })

            # Compter les réservations qui chevauchent la période
            conflits = db["reservations"].count_documents({
                "storage": storage["_id"],
                "status": {"$in": ["EN_ATTENTE", "APPROUVÉ", "CONFIRMÉ"]},
                "reservedFrom": {"$lt": date_fin},
                "reservedTo": {"$gt": date_debut}
            })

            capacite_reservee = storage.get("reservedCapacity", 0)
            capacite_disponible = storage["capacity"] - capacite_reservee

            # Calcul du coût estimé
            nb_jours = (date_fin - date_debut).days
            quantite = input.get("quantite_tonnes", 0)
            cout_estime = 0
            if quantite and storage.get("costPerKgPerDay"):
                cout_estime = quantite * 1000 * storage["costPerKgPerDay"] * nb_jours

            return json.dumps(serialize({
                "stockage": storage["name"],
                "ville": storage["address"]["city"],
                "disponible": storage["isAvailable"] and capacite_disponible > 0,
                "capacite_totale": f"{storage['capacity']} {storage['capacityUnit']}",
                "capacite_disponible": f"{capacite_disponible} {storage['capacityUnit']}",
                "periode_demandee": {
                    "du": date_debut.strftime("%d/%m/%Y"),
                    "au": date_fin.strftime("%d/%m/%Y"),
                    "nb_jours": nb_jours
                },
                "cout_estime_fcfa": cout_estime if cout_estime else "Non calculé",
                "tarif": f"{storage.get('costPerKgPerDay', '?')} FCFA/kg/jour",
                "conflits_reservation": conflits
            }), ensure_ascii=False)

        # ---- RESERVATIONS D'UN UTILISATEUR ----
        elif name == "mes_reservations":
            query = {}
            if input.get("user_id"):
                query["user"] = ObjectId(input["user_id"])
            if input.get("statut"):
                query["status"] = input["statut"].upper()

            reservations = list(db["reservations"].find(
                query,
                {"__v": 0, "statusHistory": 0}
            ).sort("createdAt", -1).limit(10))

            # Enrichir avec nom du stockage
            for r in reservations:
                storage = db["storages"].find_one(
                    {"_id": r["storage"]}, {"name": 1, "address": 1}
                )
                if storage:
                    r["stockage_info"] = storage
                r.pop("storage", None)

            return json.dumps(serialize(reservations), ensure_ascii=False)

        # ---- PRIX ET TARIFS ----
        elif name == "obtenir_tarifs":
            if input.get("type") == "stockage":
                results = list(db["storages"].find(
                    {"isAvailable": True},
                    {
                        "name": 1, "storageType": 1, "location": 1,
                        "costPerKgPerDay": 1, "capacity": 1,
                        "capacityUnit": 1, "reservedCapacity": 1,
                        "productType": 1, "address": 1
                    }
                ))
                return json.dumps(serialize(results), ensure_ascii=False)

            elif input.get("type") == "transport":
                results = list(db["users"].find(
                    {"roles": "TRANSPORTEUR", "isActive": True},
                    {
                        "name": 1, "vehicleType": 1, "vehicleCapacity": 1,
                        "transportRate": 1, "transportPricing": 1,
                        "location": 1, "serviceZones": 1
                    }
                ))
                return json.dumps(serialize(results), ensure_ascii=False)

        return json.dumps({"erreur": f"Outil inconnu : {name}"})

    except Exception as e:
        return json.dumps({"erreur": str(e)})


# --- Définition des outils Claude ---
TOOLS = [
    {
        "name": "rechercher_stockages_disponibles",
        "description": (
            "Recherche les stockages (silos, hangars, chambres froides) disponibles sur la plateforme. "
            "Permet de filtrer par ville, région, type de stockage, capacité minimale ou type de produit."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "ville": {"type": "string", "description": "Ville ex: Dakar, Kaolack, Saint-Louis"},
                "region": {"type": "string", "description": "Région du Sénégal"},
                "type_stockage": {"type": "string", "enum": ["SILO", "HANGAR", "ENTREPOT", "CHAMBRE_FROIDE"], "description": "Type de stockage"},
                "capacite_min": {"type": "number", "description": "Capacité minimale en tonnes"},
                "produit": {"type": "string", "description": "Type de produit ex: maïs, arachide, riz"}
            }
        }
    },
    {
        "name": "detail_stockage",
        "description": "Retourne les détails complets d'un stockage spécifique : tarifs, équipements, horaires, propriétaire, capacité disponible.",
        "input_schema": {
            "type": "object",
            "properties": {
                "storage_id": {"type": "string", "description": "ID MongoDB du stockage"}
            },
            "required": ["storage_id"]
        }
    },
    {
        "name": "verifier_disponibilite_stockage",
        "description": (
            "Vérifie si un stockage est disponible sur une période donnée et estime le coût total. "
            "Indispensable avant toute réservation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "storage_id": {"type": "string", "description": "ID MongoDB du stockage"},
                "date_debut": {"type": "string", "description": "Date de début au format YYYY-MM-DD"},
                "date_fin": {"type": "string", "description": "Date de fin au format YYYY-MM-DD"},
                "quantite_tonnes": {"type": "number", "description": "Quantité en tonnes pour estimer le coût"}
            },
            "required": ["storage_id", "date_debut", "date_fin"]
        }
    },
    {
        "name": "rechercher_transporteurs_disponibles",
        "description": "Recherche les transporteurs disponibles sur la plateforme, filtrables par zone géographique, type de véhicule ou capacité.",
        "input_schema": {
            "type": "object",
            "properties": {
                "zone": {"type": "string", "description": "Zone ou ville de départ/arrivée"},
                "type_vehicule": {"type": "string", "description": "Type de véhicule ex: camion, benne, frigorifique"},
                "capacite_min": {"type": "number", "description": "Capacité minimale du véhicule en tonnes"}
            }
        }
    },
    {
        "name": "obtenir_tarifs",
        "description": "Liste tous les tarifs disponibles pour les stockages ou les transporteurs.",
        "input_schema": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": ["stockage", "transport"], "description": "Type de tarif souhaité"}
            },
            "required": ["type"]
        }
    },
    {
        "name": "mes_reservations",
        "description": "Récupère les réservations d'un utilisateur, avec possibilité de filtrer par statut.",
        "input_schema": {
            "type": "object",
            "properties": {
                "user_id": {"type": "string", "description": "ID MongoDB de l'utilisateur"},
                "statut": {
                    "type": "string",
                    "enum": ["EN_ATTENTE", "APPROUVÉ", "CONFIRMÉ", "REJETÉ", "ANNULÉ", "TERMINÉ"],
                    "description": "Filtrer par statut de réservation"
                }
            }
        }
    }
]
