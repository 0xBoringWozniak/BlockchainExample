import json
import time

from typing import Dict, Optional
from hashlib import sha256


class Transaction:
    """
    A class to represent a transaction in a blockchain.
    """
    def __init__(self,
                 sender_address: str, recipient_address: str,
                 value: float = 0, data: str = '',
                 timestamp: Optional[float] = None,
                ):
        """

        Args:
            sender_address (str): sender's address
            recipient_address (str): recipient's address
            value (float): value of the transaction
            data (str, optional): data of the transaction. Defaults to ''.
            timestamp (float, optional): creation time. Defaults to now.
                Two otherwise identical transactions get different hashes
                thanks to the timestamp, so a legitimate repeated payment
                is not confused with a replay of an old one.
        """
        self.sender_address: str = sender_address
        self.recipient_address: str = recipient_address
        self.value: float = value
        self.data: str = data
        self.timestamp: float = time.time() if timestamp is None else timestamp
        self.tx_hash: str = self.compute_hash()

    def to_dict(self) -> Dict:
        """
        Fields of the transaction that are covered by its hash.
        """
        return {
            'sender_address': self.sender_address,
            'recipient_address': self.recipient_address,
            'value': self.value,
            'data': self.data,
            'timestamp': self.timestamp,
        }

    def compute_hash(self) -> str:
        """
        A function that returns the hash of the transaction contents.
        """
        return sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()

    def validate(self) -> Optional[str]:
        """
        Check the transaction on its own, without looking at the chain.

        Returns:
            Optional[str]: None if the transaction is well formed,
                otherwise a short description of the problem.
        """
        if not self.sender_address or not self.recipient_address:
            return 'empty address'
        if self.sender_address == self.recipient_address:
            return 'sender equals recipient'
        if not isinstance(self.value, (int, float)) or isinstance(self.value, bool):
            return 'value is not a number'
        if self.value <= 0:
            return 'value must be positive'
        if self.tx_hash != self.compute_hash():
            return 'hash does not match contents'
        return None

    def to_json(self) -> str:
        """
        Convert object to json string

        Returns:
            str: json string
        """
        return json.dumps({**self.to_dict(), 'tx_hash': self.tx_hash}, sort_keys=True)

    def __str__(self) -> str:
        return self.to_json()

    def __repr__(self) -> str:
        return self.to_json()

    def __hash__(self) -> int:
        return hash(self.tx_hash)

    def __eq__(self, other) -> bool:
        if not isinstance(other, Transaction):
            return NotImplemented
        return self.tx_hash == other.tx_hash
