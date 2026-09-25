import logging
import threading
import time

from typing import Dict, List, Optional, Set
from copy import deepcopy

from blockchain.transaction import Transaction
from blockchain.block import Block


logger = logging.getLogger('blockchain')


class BlockchainPeer:
    """
    A single node of the network. It keeps its own copy of the chain and its
    own mempool, mines candidate blocks and verifies blocks mined by others.
    """
    difficulty = 4  # number of leading hex zeros required from a block hash
    _genesis_cache: Dict[int, Block] = {}  # difficulty -> genesis block, mined once per process

    # Mining status values, useful for visualisation
    IDLE = 'idle'
    MINING = 'mining'
    FOUND = 'found'
    STOPPED = 'stopped'

    def __init__(self, peer_name: str, hashrate: Optional[int] = None):
        """

        Args:
            peer_name (str): name of the peer
            hashrate (int, optional): upper limit of hashes per second this
                peer is allowed to try. None means "as fast as possible".
                Different limits let you simulate miners with different
                computing power on a single machine.
        """
        self.peer_name: str = peer_name
        self.hashrate: Optional[int] = hashrate
        self.unconfirmed_transactions: List[Transaction] = []  # mempool
        self.chain: List[Block] = []
        self.mining_attempts: int = 0
        self.mining_status: str = BlockchainPeer.IDLE
        self.__init_blockchain()

    # ------------------------------------------------------------------ chain

    def create_genesis_block(self) -> None:
        """
        A function to generate genesis block and appends it to
        the chain. The block has index 0, previous_hash as 0, and
        a valid hash. Every peer builds exactly the same genesis block
        because all its fields are deterministic.
        """
        cached = BlockchainPeer._genesis_cache.get(self.difficulty)
        if cached is None:
            cached = Block(
                index=0, transactions=[],
                author='Satoshi', timestamp=0,
                nonce=0, previous_hash="0",
            )
            # genesis is not a race, mine it at full speed regardless of hashrate
            hashrate, self.hashrate = self.hashrate, None
            cached.hash = self.proof_of_work(cached)
            self.hashrate = hashrate
            self.mining_status = BlockchainPeer.IDLE
            BlockchainPeer._genesis_cache[self.difficulty] = cached
        genesis_block = deepcopy(cached)
        self.chain = [genesis_block]
        logger.info(f"{self.peer_name} | Created genesis block {genesis_block.to_json()}")

    def __init_blockchain(self):
        logger.info(f"{self.peer_name} | Initializing blockchain")
        self.chain = []
        self.create_genesis_block()

    @property
    def last_block(self) -> Block:
        return self.chain[-1]

    @property
    def confirmed_tx_hashes(self) -> Set[str]:
        """
        Hashes of all transactions already included in the chain.
        """
        hashes: Set[str] = set()
        for block in self.chain:
            hashes |= block.tx_hashes
        return hashes

    # ---------------------------------------------------------------- mempool

    def validate_transaction(self, transaction: Transaction) -> Optional[str]:
        """
        Check whether the transaction can be accepted into the mempool.

        Returns:
            Optional[str]: None if the transaction is acceptable,
                otherwise a short description of the problem.
        """
        problem = transaction.validate()
        if problem is not None:
            return problem
        if transaction in self.unconfirmed_transactions:
            return 'already in mempool'
        if transaction.tx_hash in self.confirmed_tx_hashes:
            return 'already in chain (replay)'
        return None

    def add_new_transaction(self, transaction: Transaction) -> bool:
        """
        Put the transaction into the mempool if it is valid.

        Returns:
            bool: True if the transaction was accepted
        """
        problem = self.validate_transaction(transaction)
        if problem is not None:
            logger.warning(f"{self.peer_name} | Rejected transaction {transaction.to_json()}: {problem}")
            return False
        self.unconfirmed_transactions.append(transaction)
        logger.info(f"{self.peer_name} | Added transaction {transaction.to_json()}")
        return True

    def _remove_confirmed(self, block: Block) -> None:
        """
        Drop from the mempool the transactions that made it into the block.
        Everything else stays and waits for the next block.
        """
        confirmed = block.tx_hashes
        self.unconfirmed_transactions = [
            tx for tx in self.unconfirmed_transactions if tx.tx_hash not in confirmed
        ]

    # ----------------------------------------------------------------- mining

    def proof_of_work(self, block: Block, stop: Optional[threading.Event] = None) -> Optional[str]:
        """
        Function that tries different values of nonce to get a hash
        that satisfies our difficulty criteria.

        Args:
            block (Block): block to be mined
            stop (threading.Event, optional): when set by the network, mining
                is abandoned because somebody else has already found a block

        Returns:
            Optional[str]: hash of the mined block, or None if mining was stopped
        """
        block.nonce = 0
        self.mining_attempts = 0
        self.mining_status = BlockchainPeer.MINING
        target = '0' * self.difficulty
        started = time.perf_counter()

        while stop is None or not stop.is_set():
            computed_hash = block.compute_hash()
            self.mining_attempts += 1
            if computed_hash.startswith(target):
                self.mining_status = BlockchainPeer.FOUND
                return computed_hash
            block.nonce += 1
            self._throttle(started)

        self.mining_status = BlockchainPeer.STOPPED
        return None

    def _throttle(self, started: float) -> None:
        """
        Sleep just enough to keep the hashrate within the configured limit.
        """
        if self.hashrate is None or self.mining_attempts % 64:
            return
        expected = self.mining_attempts / self.hashrate
        elapsed = time.perf_counter() - started
        if expected > elapsed:
            time.sleep(expected - elapsed)

    def mine(self, stop: Optional[threading.Event] = None) -> Optional[Block]:
        """
        Build a candidate block from the pending transactions and find a
        Proof Of Work for it. The block is NOT appended to the chain here:
        it has to be announced to the network and accepted through
        `receive_block`, exactly like a block mined by anybody else.

        Args:
            stop (threading.Event, optional): see `proof_of_work`

        Returns:
            Optional[Block]: the mined block, or None if there was nothing
                to mine or mining was stopped by the network
        """
        logger.info(f"{self.peer_name} | Start mining")

        if not self.unconfirmed_transactions:
            logger.info(f"{self.peer_name} | No transactions to mine")
            self.mining_status = BlockchainPeer.IDLE
            return None

        last_block: Block = self.last_block
        new_block = Block(
            index=last_block.index + 1,
            transactions=self.unconfirmed_transactions,
            author=self.peer_name,
            timestamp=time.time(),
            previous_hash=last_block.hash,
            nonce=0,
        )
        proof = self.proof_of_work(new_block, stop)
        if proof is None:
            logger.info(f"{self.peer_name} | Mining stopped after {self.mining_attempts} attempts, "
                        f"{len(self.unconfirmed_transactions)} transactions stay in mempool")
            return None

        new_block.hash = proof
        logger.info(f"{self.peer_name} | Found proof {proof} after {self.mining_attempts} attempts")
        return new_block

    # ----------------------------------------------------------- verification

    def receive_block(self, block: Block) -> Optional[str]:
        """
        Verify a block announced by the network and append it to the chain.
        Verification includes:
        * The previous_hash referred in the block and the hash of latest block
          in the chain match.
        * The proof of work is valid.
        * Every transaction is well formed and not a replay.

        Args:
            block (Block): block to be added

        Returns:
            Optional[str]: None if the block was accepted,
                otherwise a short description of the problem.
        """
        logger.info(f"{self.peer_name} | Received block {block.to_json()}")
        problem = self._check_block(block, self.last_block, self.confirmed_tx_hashes)
        if problem is not None:
            logger.error(f"{self.peer_name} | Rejected block {block.index}: {problem}")
            return problem

        self.chain.append(block)
        self._remove_confirmed(block)
        logger.info(f"{self.peer_name} | Added block {block.index} {block.hash}")
        return None

    def replace_chain(self, chain: List[Block]) -> bool:
        """
        Longest chain rule. Take the given chain instead of our own if it is
        valid and longer, or if our own chain turned out to be invalid.

        Args:
            chain (List[Block]): chain to switch to

        Returns:
            bool: True if our chain was replaced
        """
        if not BlockchainPeer.check_chain_validity(chain):
            return False
        own_is_valid = BlockchainPeer.check_chain_validity(self.chain)
        if own_is_valid and len(chain) <= len(self.chain):
            return False

        logger.info(f"{self.peer_name} | Replacing chain of length {len(self.chain)} "
                    f"with chain of length {len(chain)}")
        self.chain = deepcopy(chain)
        confirmed = self.confirmed_tx_hashes
        self.unconfirmed_transactions = [
            tx for tx in self.unconfirmed_transactions if tx.tx_hash not in confirmed
        ]
        return True

    @classmethod
    def is_valid_proof(cls, block: Block, block_hash: Optional[str]) -> bool:
        """
        Check if block_hash is valid hash of block and satisfies
        the difficulty criteria.

        Args:
            block (Block): block to be verified
            block_hash (str): hash of the block to be verified

        Returns:
            bool: True if block_hash is valid, False otherwise
        """
        return (block_hash is not None and
                block_hash.startswith('0' * cls.difficulty) and
                block_hash == block.compute_hash())

    @classmethod
    def _check_block(cls, block: Block, previous: Optional[Block], confirmed: Set[str]) -> Optional[str]:
        """
        Verify a single block against its predecessor.

        Args:
            block (Block): block to be verified
            previous (Block): the block it should extend, None for genesis
            confirmed (Set[str]): hashes of transactions already in the chain

        Returns:
            Optional[str]: None if the block is valid, otherwise the problem
        """
        if previous is None:
            if block.index != 0 or block.previous_hash != "0":
                return 'bad genesis block'
        else:
            if block.index != previous.index + 1:
                return f'bad index {block.index}, expected {previous.index + 1}'
            if block.previous_hash != previous.hash:
                return 'previous_hash does not match the tip of the chain'
        if not cls.is_valid_proof(block, block.hash):
            return 'invalid proof of work'
        seen: Set[str] = set()
        for tx in block.transactions:
            problem = tx.validate()
            if problem is not None:
                return f'bad transaction {tx.tx_hash[:8]}: {problem}'
            if tx.tx_hash in confirmed or tx.tx_hash in seen:
                return f'transaction {tx.tx_hash[:8]} is a replay'
            seen.add(tx.tx_hash)
        return None

    @classmethod
    def check_chain_validity(cls, chain: List[Block]) -> bool:
        """
        Verify every block of the chain from genesis to the tip.
        """
        if not chain:
            return False
        previous: Optional[Block] = None
        confirmed: Set[str] = set()
        for block in chain:
            problem = cls._check_block(block, previous, confirmed)
            if problem is not None:
                logger.error(f"Invalid chain at block {block.index}: {problem}")
                return False
            confirmed |= block.tx_hashes
            previous = block
        return True

    def get_chain(self) -> Dict:
        """
        A function that returns the chain and its length.

        Returns:
            Dict: {
                'length': int - length of the chain,
                'chain': List[Block] - list of blocks in the chain
            }
        """
        return {
            "length": len(self.chain),
            "chain": list(self.chain),
        }
