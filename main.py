from blockchain.transaction import Transaction
from blockchain.peer import BlockchainPeer
from blockchain.mainnet import BlockchainMainnet


if __name__ == '__main__':
    # three miners with different computing power (hashes per second)
    peers = [
        BlockchainPeer('Node-1', hashrate=20_000),
        BlockchainPeer('Node-2', hashrate=10_000),
        BlockchainPeer('Node-3', hashrate=5_000),
    ]
    mainnet = BlockchainMainnet(peers)

    for _ in range(3):
        mainnet.add_new_transaction(Transaction('Alice', 'Bob', 100))
        mainnet.add_new_transaction(Transaction('Bob', 'Alice', 50))
        mainnet.add_new_transaction(Transaction('Alice', 'Charlie', 200))
        result = mainnet.run_mining()
        print(f"{result.winner.peer_name} mined block {result.block.index} "
              f"in {result.elapsed:.2f}s with nonce {result.block.nonce}: {result.block.hash}")

    print(mainnet.get_chain())
