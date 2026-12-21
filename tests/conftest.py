import os

# Les tests ne doivent pas dépendre du .env local (ex. ENABLE_DEV_TOKEN=true).
os.environ["ENABLE_DEV_TOKEN"] = "false"
