import logging

from blockchain.block import Block
from blockchain.transaction import Transaction
from blockchain.peer import BlockchainPeer
from blockchain.mainnet import BlockchainMainnet, MiningRound


# Configure the logging system once for the whole package.
# Activity of peers and the mainnet is written to `blockchain.log`.
logger = logging.getLogger('blockchain')
logger.setLevel(logging.INFO)
if not logger.handlers:
    _handler = logging.FileHandler('blockchain.log')
    _handler.setFormatter(
        logging.Formatter('%(asctime)s | %(name)s | %(levelname)s | %(message)s')
    )
    logger.addHandler(_handler)


__all__ = [
    'Block',
    'Transaction',
    'BlockchainPeer',
    'BlockchainMainnet',
    'MiningRound',
]
