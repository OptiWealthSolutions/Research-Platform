import os

# Le client de test de FastAPI envoie « Host: testserver », refusé hors des tests.
os.environ.setdefault("RP_EXTRA_HOSTS", "testserver")
