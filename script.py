# script.py

import os
import time
import logging
import json
from typing import Dict, Any, Optional

import requests
from web3 import Web3
from web3.exceptions import BlockNotFound
from web3.logs import DISCARD
from dotenv import load_dotenv

# --- Configuration ---
# Set up basic logging to see the listener's activity.
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# Load environment variables from a .env file for security and flexibility.
load_dotenv()

# --- Custom Exceptions ---
class ConfigurationError(Exception):
    """Custom exception for configuration-related errors."""
    pass

class RPCConnectionError(Exception):
    """Custom exception for errors connecting to the RPC node."""
    pass

class APIRequestError(Exception):
    """Custom exception for errors when calling the destination chain API."""
    pass


class ConfigManager:
    """
    Manages the application's configuration by loading it from environment variables.
    This class ensures that all necessary configuration parameters are present
    before the application starts, preventing runtime errors due to missing settings.
    """
    def __init__(self):
        """Initializes the ConfigManager and loads all required settings."""
        self.source_chain_rpc_url: str = self._get_env_var("SOURCE_CHAIN_RPC_URL")
        self.bridge_contract_address: str = self._get_env_var("BRIDGE_CONTRACT_ADDRESS")
        self.bridge_contract_abi_path: str = self._get_env_var("BRIDGE_CONTRACT_ABI_PATH")
        self.destination_chain_api_url: str = self._get_env_var("DESTINATION_CHAIN_API_URL")
        self.api_secret_key: str = self._get_env_var("API_SECRET_KEY")
        self.start_block: int = int(self._get_env_var("START_BLOCK", "0"))
        self.scan_interval_seconds: int = int(self._get_env_var("SCAN_INTERVAL_SECONDS", "10"))
        self.block_scan_range: int = int(self._get_env_var("BLOCK_SCAN_RANGE", "100"))
        
        self.bridge_contract_abi = self._load_contract_abi()
        logging.info("Configuration loaded successfully.")

    def _get_env_var(self, var_name: str, default: Optional[str] = None) -> str:
        """
        Retrieves an environment variable, raising a ConfigurationError if it's not set and no default is provided.
        """
        value = os.getenv(var_name, default)
        if value is None:
            raise ConfigurationError(f"Environment variable '{var_name}' is not set.")
        return value

    def _load_contract_abi(self) -> Dict[str, Any]:
        """
        Loads the bridge contract's ABI from a JSON file.
        The ABI is crucial for decoding event logs from the blockchain.
        """
        try:
            with open(self.bridge_contract_abi_path, 'r') as f:
                return json.load(f)
        except FileNotFoundError:
            raise ConfigurationError(f"ABI file not found at path: {self.bridge_contract_abi_path}")
        except json.JSONDecodeError:
            raise ConfigurationError(f"Could not decode JSON from ABI file: {self.bridge_contract_abi_path}")


class BlockchainConnector:
    """
    Handles the connection to the source blockchain's RPC node.
    It provides a robust Web3 instance and connection health checks.
    """
    def __init__(self, rpc_url: str):
        """
        Initializes the connector and establishes a connection.
        
        Args:
            rpc_url (str): The HTTP/S URL of the source chain's RPC node.
        """
        self.rpc_url = rpc_url
        self.web3: Optional[Web3] = None
        self.connect()

    def connect(self):
        """
        Establishes a connection to the RPC node. Raises an exception on failure.
        """
        try:
            self.web3 = Web3(Web3.HTTPProvider(self.rpc_url))
            if not self.is_connected():
                raise RPCConnectionError(f"Failed to connect to RPC node at {self.rpc_url}. Check the URL and node status.")
            logging.info(f"Successfully connected to blockchain node. Chain ID: {self.web3.eth.chain_id}")
        except Exception as e:
            raise RPCConnectionError(f"An error occurred while connecting to {self.rpc_url}: {e}")

    def is_connected(self) -> bool:
        """
        Checks if the Web3 instance is properly connected to the node.
        """
        return self.web3 is not None and self.web3.is_connected()

    def get_web3(self) -> Web3:
        """
        Returns the active Web3 instance.
        
        Returns:
            Web3: The configured Web3 instance.
        
        Raises:
            RPCConnectionError: If the connection is not active.
        """
        if not self.is_connected():
            logging.warning("RPC connection lost. Attempting to reconnect...")
            self.connect()
        return self.web3


class EventScanner:
    """
    Scans the source blockchain for specific events from the bridge contract.
    It manages the scanning range and processes logs efficiently.
    """
    def __init__(self, web3: Web3, contract_address: str, contract_abi: Dict[str, Any]):
        """
        Initializes the scanner with the Web3 instance and contract details.
        
        Args:
            web3 (Web3): The active Web3 instance.
            contract_address (str): The address of the bridge contract to monitor.
            contract_abi (Dict[str, Any]): The ABI of the bridge contract.
        """
        self.web3 = web3
        self.contract = web3.eth.contract(address=Web3.to_checksum_address(contract_address), abi=contract_abi)
        # We are interested in the 'TokensLocked' event for this bridge simulation.
        self.target_event = self.contract.events.TokensLocked
        logging.info(f"Event scanner initialized for contract {contract_address}.")

    def scan_for_events(self, from_block: int, to_block: int) -> list:
        """
        Scans a range of blocks for the target event.
        
        Args:
            from_block (int): The starting block number for the scan.
            to_block (int): The ending block number for the scan.
            
        Returns:
            list: A list of decoded event logs.
        """
        if from_block > to_block:
            logging.warning(f"from_block ({from_block}) cannot be greater than to_block ({to_block}). Skipping scan.")
            return []
            
        logging.info(f"Scanning for 'TokensLocked' events from block {from_block} to {to_block}...")
        try:
            event_filter = self.target_event.create_filter(fromBlock=from_block, toBlock=to_block)
            events = event_filter.get_all_entries()
            
            if events:
                logging.info(f"Found {len(events)} 'TokensLocked' event(s) in block range.")
            
            # The 'process_log' function of the event object decodes the raw log.
            # We use DISCARD here which is the default for create_filter, but can be customized.
            # The actual logs are in the `events` list.
            return events
        except BlockNotFound:
            logging.error(f"Block range [{from_block}-{to_block}] not found. The RPC node may not have this historical data.")
            return []
        except Exception as e:
            logging.error(f"An unexpected error occurred during event scanning: {e}")
            return []


class TransactionProcessor:
    """
    Processes raw event logs, validates their content, and prepares them for
    the next stage (e.g., calling the destination chain API).
    """
    def __init__(self, destination_chain_id: str = "DEST_CHAIN_SIMULATOR"):
        """
        Initializes the processor.
        
        Args:
            destination_chain_id (str): An identifier for the destination chain for logging/validation.
        """
        self.destination_chain_id = destination_chain_id
        logging.info(f"Transaction processor initialized for destination: {self.destination_chain_id}")

    def process_event(self, event_log: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Validates and transforms a single event log into a structured payload.
        
        Args:
            event_log (Dict[str, Any]): A raw event log from web3.py.
            
        Returns:
            Optional[Dict[str, Any]]: A structured dictionary payload for the destination chain API,
                                      or None if the event is invalid.
        """
        try:
            args = event_log['args']
            # Basic validation based on a simulated 'TokensLocked' event structure.
            # Event TokensLocked(address indexed user, string destinationAddress, uint256 amount, uint256 nonce);
            required_keys = ['user', 'destinationAddress', 'amount', 'nonce']
            if not all(key in args for key in required_keys):
                logging.warning(f"Event log is missing required arguments. Log: {event_log}")
                return None

            if args['amount'] <= 0:
                logging.warning(f"Invalid amount in event: {args['amount']}. Skipping.")
                return None

            # Construct the payload for the destination chain relayer.
            payload = {
                "sourceTransactionHash": event_log['transactionHash'].hex(),
                "sourceBlockNumber": event_log['blockNumber'],
                "user": args['user'],
                "destinationAddress": args['destinationAddress'],
                "amount": args['amount'],
                "nonce": args['nonce'],
                "destinationChain": self.destination_chain_id
            }
            logging.info(f"Successfully processed event for transaction {payload['sourceTransactionHash']}")
            return payload
        except Exception as e:
            logging.error(f"Failed to process event log: {event_log}. Error: {e}")
            return None


class DestinationChainAPI:
    """
    Simulates interaction with the destination chain by making an API call
    to a relayer or oracle service.
    """
    def __init__(self, api_url: str, api_secret: str):
        """
        Initializes the API client.
        
        Args:
            api_url (str): The endpoint of the destination chain's relayer API.
            api_secret (str): A secret key for authenticating with the API.
        """
        self.api_url = api_url
        self.headers = {
            "Content-Type": "application/json",
            "X-API-Key": api_secret
        }

    def trigger_mint_on_destination(self, payload: Dict[str, Any]) -> bool:
        """
        Sends the processed event data to the destination chain's API.
        This simulates instructing the destination chain to mint new tokens.
        
        Args:
            payload (Dict[str, Any]): The data of the locked transaction.
            
        Returns:
            bool: True if the API call was successful, False otherwise.
        """
        tx_hash = payload.get("sourceTransactionHash", "N/A")
        logging.info(f"Sending request to destination chain API for tx {tx_hash}...")
        try:
            response = requests.post(self.api_url, headers=self.headers, json=payload, timeout=15)
            response.raise_for_status()  # Raises an HTTPError for bad responses (4xx or 5xx)

            response_data = response.json()
            if response_data.get("status") == "success":
                logging.info(f"API call successful for tx {tx_hash}. Destination tx ID: {response_data.get('destinationTxId')}")
                return True
            else:
                logging.error(f"API call for tx {tx_hash} failed with status: {response_data.get('message')}")
                return False
        except requests.exceptions.Timeout:
            raise APIRequestError(f"API request timed out for tx {tx_hash}.")
        except requests.exceptions.RequestException as e:
            raise APIRequestError(f"API request failed for tx {tx_hash}. Error: {e}")


class BridgeListenerService:
    """
    The main orchestrator class that runs the cross-chain bridge listener.
    It integrates all components and manages the main event processing loop.
    """
    def __init__(self, config: ConfigManager):
        """
        Initializes the entire service.
        """
        self.config = config
        self.blockchain_connector = BlockchainConnector(config.source_chain_rpc_url)
        self.event_scanner = EventScanner(
            self.blockchain_connector.get_web3(),
            config.bridge_contract_address,
            config.bridge_contract_abi
        )
        self.transaction_processor = TransactionProcessor()
        self.destination_api = DestinationChainAPI(config.destination_chain_api_url, config.api_secret_key)
        
        # State management: keeps track of the last block successfully scanned.
        self.last_scanned_block = config.start_block
        logging.info(f"Bridge Listener Service initialized. Will start scanning from block {self.last_scanned_block}.")

    def run(self):
        """
        Starts the main event loop for the listener service.
        This loop continuously polls the blockchain for new events.
        """
        logging.info("Starting listener service...")
        while True:
            try:
                web3 = self.blockchain_connector.get_web3()
                latest_block = web3.eth.block_number
                
                # Determine the range of blocks to scan in this iteration.
                # We subtract a few blocks from the latest to avoid issues with chain reorgs.
                safe_latest_block = latest_block - 3 
                
                if self.last_scanned_block >= safe_latest_block:
                    logging.info(f"No new blocks to scan. Current head: {latest_block}. Waiting...")
                    time.sleep(self.config.scan_interval_seconds)
                    continue

                # To avoid overwhelming the RPC node, we scan in chunks.
                to_block = min(self.last_scanned_block + self.config.block_scan_range, safe_latest_block)
                
                events = self.event_scanner.scan_for_events(self.last_scanned_block + 1, to_block)
                
                for event in events:
                    payload = self.transaction_processor.process_event(event)
                    if payload:
                        try:
                            success = self.destination_api.trigger_mint_on_destination(payload)
                            if not success:
                                # In a real system, this would trigger a retry mechanism or an alert.
                                logging.error(f"Failed to relay event for tx {payload['sourceTransactionHash']}. Manual intervention may be required.")
                        except APIRequestError as e:
                            logging.error(f"API Error for tx {payload['sourceTransactionHash']}: {e}. Will retry on next cycle.")
                            # Don't update last_scanned_block so we can retry this block range.
                            break # Break from processing events in this chunk
                else: # This 'else' belongs to the 'for' loop, it runs if the loop completes without a 'break'.
                    # If all events in the chunk were processed successfully, update the state.
                    self.last_scanned_block = to_block
                
                # If we are far behind, continue immediately to the next chunk. Otherwise, wait.
                if to_block >= safe_latest_block:
                    time.sleep(self.config.scan_interval_seconds)

            except RPCConnectionError as e:
                logging.error(f"RPC Connection Error: {e}. Retrying in 60 seconds...")
                time.sleep(60)
            except Exception as e:
                logging.critical(f"An unhandled exception occurred in the main loop: {e}", exc_info=True)
                logging.info("Service will try to recover in 30 seconds.")
                time.sleep(30)


def main():
    """
    Entry point of the script.
    It sets up a mock environment for demonstration purposes if required files are missing.
    """
    # --- MOCK SETUP FOR DEMONSTRATION ---
    # In a real scenario, these files and env vars would be securely managed.
    if not os.path.exists('.env'):
        print("'.env' file not found. Creating a mock .env file for demonstration.")
        with open('.env', 'w') as f:
            f.write("SOURCE_CHAIN_RPC_URL=https://rpc.ankr.com/eth_sepolia\n")
            f.write("BRIDGE_CONTRACT_ADDRESS=0xDc64a140Aa3E981100a9becA4E685f962f0cF6C9\n") # Example address
            f.write("BRIDGE_CONTRACT_ABI_PATH=mock_abi.json\n")
            f.write("DESTINATION_CHAIN_API_URL=https://api.mock-destination-chain.com/mint\n") # Mock endpoint
            f.write("API_SECRET_KEY=super-secret-key-12345\n")
            f.write("START_BLOCK=5600000\n")
            f.write("SCAN_INTERVAL_SECONDS=15\n")
            f.write("BLOCK_SCAN_RANGE=500\n")

    if not os.path.exists('mock_abi.json'):
        print("'mock_abi.json' not found. Creating a mock ABI file for demonstration.")
        # This is a simplified ABI for an event we are listening for.
        mock_abi = [
            {
                "anonymous": False,
                "inputs": [
                    {"indexed": True, "internalType": "address", "name": "user", "type": "address"},
                    {"indexed": False, "internalType": "string", "name": "destinationAddress", "type": "string"},
                    {"indexed": False, "internalType": "uint256", "name": "amount", "type": "uint256"},
                    {"indexed": True, "internalType": "uint256", "name": "nonce", "type": "uint256"}
                ],
                "name": "TokensLocked",
                "type": "event"
            }
        ]
        with open('mock_abi.json', 'w') as f:
            json.dump(mock_abi, f)
    # --- END OF MOCK SETUP ---
    
    try:
        config = ConfigManager()
        service = BridgeListenerService(config)
        # Note: This is a simulation. It will connect to a public RPC but the contract address and API are examples.
        # It will scan blocks and log its progress. To see event logs, the contract would need to be real and active.
        print("---")
        print("Running Cross-Chain Bridge Event Listener Simulation.")
        print("This script will continuously scan the source blockchain for 'TokensLocked' events.")
        print(f"Starting from block: {config.start_block} on {config.source_chain_rpc_url}")
        print("Press Ctrl+C to stop.")
        print("---")
        service.run()
    except ConfigurationError as e:
        logging.critical(f"Failed to start service due to a configuration error: {e}")
    except Exception as e:
        logging.critical(f"A fatal error occurred during service initialization: {e}")

if __name__ == "__main__":
    main()
