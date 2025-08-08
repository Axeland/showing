# Showing: Cross-Chain Bridge Event Listener Simulation

This repository contains a Python-based simulation of a crucial component in a cross-chain bridge architecture: the **Event Listener Service**. This service, often part of a larger network of oracles or relayers, is responsible for monitoring a source blockchain for specific events (e.g., token deposits) and initiating the corresponding action on a destination blockchain (e.g., minting wrapped tokens).

This script is designed to be architecturally sound, robust, and well-documented, serving as a comprehensive example of how such a system can be built.

## Concept

A cross-chain bridge enables the transfer of assets or data from one blockchain to another. A common pattern is the "lock-and-mint" mechanism:
1.  **Lock:** A user locks tokens in a smart contract on the source chain (e.g., Ethereum). This action emits a `TokensLocked` event.
2.  **Verify:** A network of off-chain listeners (oracles/relayers) detects this event, waits for a few block confirmations to ensure finality, and validates the transaction.
3.  **Mint:** The listeners then submit a signed message to a smart contract on the destination chain (e.g., Polygon), authorizing it to mint an equivalent amount of "wrapped" tokens for the user.

This script simulates the "Verify" step. It connects to a source chain's RPC node, scans for `TokensLocked` events, processes them, and calls a (mock) API representing the "Mint" trigger on the destination chain.

## Code Architecture

The application is built with a modular, class-based architecture to ensure separation of concerns, testability, and maintainability.

-   **`ConfigManager`**:
    -   **Responsibility**: Loads all necessary configuration from environment variables (using a `.env` file).
    -   **Details**: It fetches RPC URLs, contract addresses, API keys, and other operational parameters. It will raise a `ConfigurationError` if any required setting is missing, ensuring a safe startup.

-   **`BlockchainConnector`**:
    -   **Responsibility**: Manages the connection to the source chain's RPC node via `web3.py`.
    -   **Details**: It handles the initial connection and provides a health check (`is_connected`). It also includes logic to attempt reconnection if the connection is lost, adding resilience.

-   **`EventScanner`**:
    -   **Responsibility**: Scans a specified range of blocks for contract events.
    -   **Details**: It uses the `web3.py` contract object and event filters (`create_filter`) to efficiently query the blockchain for logs matching the `TokensLocked` event signature.

-   **`TransactionProcessor`**:
    -   **Responsibility**: Takes raw event data from the scanner, validates it, and transforms it into a standardized payload.
    -   **Details**: It checks for required fields (e.g., `amount > 0`) and formats the data into a clean JSON object suitable for the destination chain's API. This isolates the business logic of event validation.

-   **`DestinationChainAPI`**:
    -   **Responsibility**: Interacts with the destination chain's relayer network.
    -   **Details**: It uses the `requests` library to send the processed transaction data as a POST request to a mock API endpoint. In a real-world scenario, this API would trigger the minting process on the destination chain. It handles API authentication via headers and manages request timeouts and errors.

-   **`BridgeListenerService`**:
    -   **Responsibility**: The main orchestrator.
    -   **Details**: It initializes all the other components and runs the main application loop. It manages the state (i.e., `last_scanned_block`), determines which blocks to scan next, coordinates the flow of data from scanning to processing to API submission, and implements top-level error handling and recovery.

### Data Flow Diagram
```
[Start]
   |
   v
[BridgeListenerService.run()] Main Loop
   |
   +--> [BlockchainConnector] Get latest block number
   |
   +--> [EventScanner] Scan block range (last_scanned_block to latest_block)
   |       |
   |       v (Events Found)
   |       +--> For each event:
   |              |
   |              v
   |              [TransactionProcessor] Validate and format event data
   |              |
   |              v (Payload Created)
   |              [DestinationChainAPI] Send payload to relayer API
   |              |
   |              v (API Success)
   |              (Loop to next event)
   |
   +--> (Loop finishes) Update last_scanned_block
   |
   +--> Wait for next interval
   |
[Loop back to start]
```

## How it Works

1.  **Initialization**: Upon starting, the `main` function creates a `ConfigManager` to load settings and then instantiates the `BridgeListenerService`. The service initializes all its child components.
2.  **Connection**: The `BlockchainConnector` establishes a connection to the specified RPC endpoint.
3.  **Scanning Loop**: The `BridgeListenerService` enters an infinite `while` loop.
4.  **Block Range Calculation**: In each iteration, it fetches the latest block number from the source chain. It defines a "safe" range to scan, typically a few blocks behind the chain head to avoid dealing with block reorganizations.
5.  **Event Filtering**: It calls the `EventScanner` to query this block range for any logs emitted by the configured bridge contract that match the `TokensLocked` event.
6.  **Processing**: If events are found, they are passed one-by-one to the `TransactionProcessor`. The processor validates the event's arguments (e.g., amount, addresses) and constructs a clean JSON payload.
7.  **Relaying**: The payload is handed to the `DestinationChainAPI`, which sends it as an authenticated POST request to the destination chain's relayer API.
8.  **State Update**: Once a chunk of blocks has been scanned and all its events processed successfully, the service updates its `last_scanned_block` state variable. This ensures that if the service restarts, it can resume from where it left off without reprocessing old events or skipping new ones.
9.  **Error Handling**: The service includes robust error handling for RPC connection failures, API timeouts, and unexpected exceptions, with built-in retry logic and cooldown periods.

## Usage Example

### 1. Prerequisites
- Python 3.8+
- `pip` package manager

### 2. Installation
Clone the repository and install the required dependencies.
```bash
git clone https://github.com/your-username/showing.git
cd showing
pip install -r requirements.txt
```

### 3. Configuration
The script is configured via a `.env` file. If the file does not exist, the script will automatically create a mock `.env` file and a `mock_abi.json` for demonstration purposes.

You can edit the `.env` file to point to a real RPC node and contract:
```ini
# .env file
# RPC endpoint for the source chain (e.g., Ethereum, Sepolia testnet)
SOURCE_CHAIN_RPC_URL=https://rpc.ankr.com/eth_sepolia

# Address of the bridge smart contract on the source chain
BRIDGE_CONTRACT_ADDRESS=0xDc64a140Aa3E981100a9becA4E685f962f0cF6C9

# Path to the JSON ABI file for the bridge contract
BRIDGE_CONTRACT_ABI_PATH=mock_abi.json

# API endpoint for the destination chain's relayer service
DESTINATION_CHAIN_API_URL=https://api.mock-destination-chain.com/mint

# Secret key for authenticating with the destination API
API_SECRET_KEY=super-secret-key-12345

# The block number to start scanning from. Set to 0 to scan from the beginning.
START_BLOCK=5600000

# Time in seconds to wait between scanning cycles if the listener is caught up.
SCAN_INTERVAL_SECONDS=15

# Maximum number of blocks to scan in a single RPC request.
BLOCK_SCAN_RANGE=500
```

### 4. Running the Listener
Execute the script from your terminal:
```bash
python script.py
```

### Expected Output
The console will display logs indicating the service's status, such as successful connections, the blocks it's scanning, and any events it finds and processes.

```log
---
Running Cross-Chain Bridge Event Listener Simulation.
This script will continuously scan the source blockchain for 'TokensLocked' events.
Starting from block: 5600000 on https://rpc.ankr.com/eth_sepolia
Press Ctrl+C to stop.
---
2023-10-27 10:30:00,123 - INFO - Configuration loaded successfully.
2023-10-27 10:30:01,456 - INFO - Successfully connected to blockchain node. Chain ID: 11155111
2023-10-27 10:30:01,457 - INFO - Event scanner initialized for contract 0xDc64a140Aa3E981100a9becA4E685f962f0cF6C9.
2023-10-27 10:30:01,458 - INFO - Transaction processor initialized for destination: DEST_CHAIN_SIMULATOR
2023-10-27 10:30:01,458 - INFO - Bridge Listener Service initialized. Will start scanning from block 5600000.
2023-10-27 10:30:01,458 - INFO - Starting listener service...
2023-10-27 10:30:02,890 - INFO - Scanning for 'TokensLocked' events from block 5600001 to 5600501...
...
# If an event is found:
2023-10-27 10:30:05,111 - INFO - Found 1 'TokensLocked' event(s) in block range.
2023-10-27 10:30:05,112 - INFO - Successfully processed event for transaction 0x...
2023-10-27 10:30:05,113 - INFO - Sending request to destination chain API for tx 0x...
# Since the API is a mock, you might not get a successful response unless you set one up.
```
To stop the service, press `Ctrl+C`.
