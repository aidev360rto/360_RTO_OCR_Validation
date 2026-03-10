import os
import sys
import json
from dotenv import load_dotenv

# Add parent dir to path so we can import modules
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
load_dotenv()

from modules.payments.stripe_sync import sync_stripe_products

def run():
    print("Starting Stripe sync...")
    stats = sync_stripe_products()
    print(json.dumps(stats, indent=2))

if __name__ == "__main__":
    run()
