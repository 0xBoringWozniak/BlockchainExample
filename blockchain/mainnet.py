import logging
import threading
import time

from typing import Dict, List, Optional, Tuple
from copy import deepcopy

from blockchain.transaction import Transaction
from blockchain.block import Block
from blockchain.peer import BlockchainPeer


logger = logging.getLogger('blockchain')


class MiningRound:
    """
    Everything that happened during one call of `BlockchainMainnet.run_mining`.
    """
    def __init__(self):
        self.winner: Optional[BlockchainPeer] = None
        self.block: Optional[Block] = None
        self.elapsed: float = 0.0
        self.attempts: Dict[str, int] = {}  # peer name -> hashes tried
        self.orphaned: List[str] = []       # peers that found a block too late
        self.accepted: Dict[str, Optional[str]] = {}  # peer name -> None or rejection reason
        self.replaced: List[str] = []       # peers that switched to a longer chain

    def __repr__(self):
        winner = self.winner.peer_name if self.winner else None
        return (f"MiningRound(winner={winner}, elapsed={self.elapsed:.2f}s, "
                f"attempts={self.attempts}, orphaned={self.orphaned}, replaced={self.replaced})")


class BlockchainMainnet:
    """
    Simulates the network that connects the peers: gossips transactions,
    runs the mining race, announces the winning block and resolves consensus.
    """

    def __init__(self, peers: List[BlockchainPeer]):
        self.peers: List[BlockchainPeer] = list(peers)

    # ----------------------------------------------------------- transactions

    def add_new_transaction(self, transaction: Transaction) -> Dict[str, bool]:
        """
        Gossip the transaction to every peer. Each peer validates it on its own.

        Returns:
            Dict[str, bool]: peer name -> whether the peer accepted it
        """
        return {peer.peer_name: peer.add_new_transaction(transaction) for peer in self.peers}

    def get_pending_txs(self) -> List[Transaction]:
        """
        Union of all mempools, without duplicates.
        """
        mempool: Dict[str, Transaction] = {}
        for peer in self.peers:
            for tx in peer.unconfirmed_transactions:
                mempool.setdefault(tx.tx_hash, tx)
        return list(mempool.values())

    # ----------------------------------------------------------------- mining

    def run_mining(self) -> MiningRound:
        """
        Run one mining race. Every peer mines its own candidate block in a
        thread. The first peer to find a valid proof sets the stop event, the
        others abandon their work and keep their transactions in the mempool.
        The winning block is announced to the network and every peer verifies
        it before appending it to its chain.

        Returns:
            MiningRound: what happened during the race
        """
        result = MiningRound()
        stop = threading.Event()
        lock = threading.Lock()
        found: List[Tuple[BlockchainPeer, Block]] = []  # in the order of finding

        def worker(peer: BlockchainPeer):
            block = peer.mine(stop)
            if block is not None:
                with lock:
                    found.append((peer, block))
                    stop.set()

        started = time.perf_counter()
        tasks = [threading.Thread(target=worker, args=(peer,), daemon=True) for peer in self.peers]
        for task in tasks:
            task.start()
        for task in tasks:
            task.join()
        result.elapsed = time.perf_counter() - started
        result.attempts = {peer.peer_name: peer.mining_attempts for peer in self.peers}

        if not found:
            logger.info("Mainnet | Nobody mined a block")
            return result

        result.winner, result.block = found[0]
        result.orphaned = [peer.peer_name for peer, _ in found[1:]]
        logger.info(f"Mainnet | {result.winner.peer_name} won the race in {result.elapsed:.2f}s"
                    + (f", orphaned blocks from {result.orphaned}" if result.orphaned else ""))

        result.accepted = self.announce(result.block)
        result.replaced = self.consensus()
        return result

    def announce(self, block: Block) -> Dict[str, Optional[str]]:
        """
        Send the block to every peer. Each peer gets its own copy and
        verifies the proof of work before appending it to its chain.

        Returns:
            Dict[str, Optional[str]]: peer name -> None if accepted, otherwise the reason
        """
        logger.info(f"Mainnet | Announcing block {block.index} {block.hash} by {block.author}")
        return {peer.peer_name: peer.receive_block(deepcopy(block)) for peer in self.peers}

    def consensus(self) -> List[str]:
        """
        Longest chain rule. Peers whose chain is shorter than the longest
        valid chain in the network, or whose chain is invalid, switch to it.

        Returns:
            List[str]: names of the peers that replaced their chain
        """
        logger.info("Mainnet | Consensus started")
        best = self.longest_chain_peer()
        if best is None:
            logger.error("Mainnet | No valid chain in the network")
            return []

        replaced = []
        for peer in self.peers:
            if peer is best:
                continue
            if peer.replace_chain(best.chain):
                replaced.append(peer.peer_name)
        logger.info(f"Mainnet | Consensus done, longest chain by {best.peer_name}, replaced {replaced}")
        return replaced

    def longest_chain_peer(self) -> Optional[BlockchainPeer]:
        """
        The peer holding the longest valid chain, None if every chain is broken.
        """
        best: Optional[BlockchainPeer] = None
        for peer in self.peers:
            if not BlockchainPeer.check_chain_validity(peer.chain):
                continue
            if best is None or len(peer.chain) > len(best.chain):
                best = peer
        return best

    def get_chain(self) -> Dict:
        """
        The longest valid chain in the network and who holds it.
        """
        best = self.longest_chain_peer()
        if best is None:
            return {'length': 0, 'chain': [], 'current_mainnet_peer_name': None,
                    'peers': [peer.peer_name for peer in self.peers]}
        chain = best.get_chain()
        chain.update({'current_mainnet_peer_name': best.peer_name})
        chain.update({'peers': [peer.peer_name for peer in self.peers]})
        return chain
