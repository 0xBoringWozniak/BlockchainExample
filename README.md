# Simple Python PoW Blockchain Network

A lightweight, educational blockchain simulation written in Python. This project demonstrates core blockchain concepts including blocks, transactions, proof-of-work mining, block propagation and the longest chain rule, all on a single machine.

## Features

* **Block & Transaction Models**: Defined in `block.py` and `transaction.py`. Transactions are validated (positive value, distinct addresses, hash matches contents) and protected from replay.
* **Peer Nodes**: Each `BlockchainPeer` keeps its own chain and mempool, mines candidate blocks and verifies blocks mined by others (`peer.py`). A peer can be given a `hashrate` limit to simulate miners of different power.
* **Mainnet Simulator**: `BlockchainMainnet` gossips transactions, runs the mining race in threads, announces the winning block and applies the longest valid chain rule (`mainnet.py`).
* **Proof-of-Work**: Simple PoW algorithm with adjustable difficulty. The first peer to find a valid nonce stops the others, losers keep their transactions for the next block.
* **Console demo**: `example.py` shows mempools, the mining race, block verification and consensus step by step.
* **Logging**: Activity and block events logged to `blockchain.log`.

## Requirements

* Python 3.7+
* `rich` for the console demo, `pytest` for the tests (see `requirements.txt`). The library itself has no dependencies.

## Installation

```bash
git clone https://github.com/0xBoringWozniak/BlockchainExample
cd BlockchainExample
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Usage

### Console demo

```bash
python example.py                       # 3 rounds
python example.py --step                # wait for Enter between stages, handy for a lecture
python example.py --rounds 5 --seed 1   # more rounds, reproducible transactions
python example.py --difficulty 5        # slower race, ~16x more attempts per block
```

Each round goes through the same steps a real network does:

1. **Transactions** are gossiped to every node and each node validates them on its own. The demo also submits a transaction with a negative value, a replay of an already confirmed transaction and a transaction that reached only one node.
2. **Mempools** of the nodes are shown side by side.
3. **Mining race**: every node mines its own candidate block in a thread, live counters show attempts and actual hashrate. The first node to find a hash with the required number of leading zeros stops the others.
4. **Announcement**: the winning block is sent to every node, each node verifies the proof of work and the `previous_hash` before appending it, then drops the confirmed transactions from its mempool.
5. **Consensus**: nodes agree because they all verified the same block. A node with a shorter or invalid chain switches to the longest valid chain in the network.

After the rounds the demo prints the chain and compares blocks mined per node with its share of hashrate.

### Library

```python
from blockchain import Transaction, BlockchainPeer, BlockchainMainnet

peers = [
    BlockchainPeer('Node-1', hashrate=20_000),
    BlockchainPeer('Node-2', hashrate=10_000),
    BlockchainPeer('Node-3', hashrate=5_000),
]
mainnet = BlockchainMainnet(peers)

mainnet.add_new_transaction(Transaction('Alice', 'Bob', 100))
result = mainnet.run_mining()
print(result.winner.peer_name, result.block.hash, result.elapsed)

print(mainnet.get_chain())
```

`python main.py` runs this minimal script.

### Tests

```bash
pytest
```

## How it works

* `Block.compute_hash()` hashes the block header: index, author, transactions, timestamp, `previous_hash` and nonce. The resulting `hash` is stored next to the header and never covers itself.
* `BlockchainPeer.proof_of_work()` increments the nonce until the hash starts with `difficulty` hex zeros. It checks a shared `threading.Event` on every attempt and gives up once somebody else has won.
* `BlockchainPeer.mine()` builds a candidate block from the mempool but does not append it. The block becomes part of the chain only through `receive_block()`, the same path used for blocks mined by anybody else.
* `BlockchainMainnet.run_mining()` starts one thread per peer, records the first block found, announces it to every peer and then runs `consensus()`, which applies the longest valid chain rule.

## License

This project is released under the MIT License. Feel free to use and modify it for educational purposes.
