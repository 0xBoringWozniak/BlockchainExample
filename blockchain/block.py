import json

from typing import Dict, List, Optional, Set
from hashlib import sha256

from blockchain.transaction import Transaction


class Block:
    """
    A class to represent a block in a blockchain.
    """
    def __init__(self,
                 index: int, transactions: List[Transaction], author: str,
                 timestamp: float, previous_hash: str, nonce: int = 0
                ):
        """

        Args:
            index (int): index of the block
            transactions (List[Transaction]): list of transactions in the block
            author (str): name of the peer that mined the block
            timestamp (float): timestamp of the block
            previous_hash (str): hash of the previous block
            nonce (int, optional): Nonce. Defaults to 0.
        """
        self.index: int = index
        self.author: str = author
        self.transactions: List[Transaction] = list(transactions)
        self.timestamp: float = timestamp
        self.previous_hash: str = previous_hash
        self.nonce: int = nonce
        # The hash is set by the miner once a valid nonce is found.
        # It is deliberately NOT part of `header()`, so the hash never
        # covers itself and can be recomputed at any time.
        self.hash: Optional[str] = None

    def header(self) -> Dict:
        """
        Fields of the block that are covered by its hash.
        """
        return {
            'index': self.index,
            'author': self.author,
            'transactions': [tx.to_dict() for tx in self.transactions],
            'timestamp': self.timestamp,
            'previous_hash': self.previous_hash,
            'nonce': self.nonce,
        }

    def compute_hash(self) -> str:
        """
        A function that return the hash of the block contents.
        """
        return sha256(json.dumps(self.header(), sort_keys=True).encode()).hexdigest()

    @property
    def tx_hashes(self) -> Set[str]:
        return {tx.tx_hash for tx in self.transactions}

    def to_dict(self) -> Dict:
        return {**self.header(), 'hash': self.hash}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True)

    def __str__(self):
        return self.to_json()

    def __repr__(self):
        return self.to_json()
