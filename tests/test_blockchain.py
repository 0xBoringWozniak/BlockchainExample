import threading
import time

import pytest

from blockchain import Block, Transaction, BlockchainPeer, BlockchainMainnet


@pytest.fixture(autouse=True)
def low_difficulty(monkeypatch):
    # keep tests fast, the logic does not depend on the difficulty value
    monkeypatch.setattr(BlockchainPeer, 'difficulty', 2)


def make_network(n=3, hashrate=None):
    peers = [BlockchainPeer(f'Node-{i}', hashrate=hashrate) for i in range(n)]
    return peers, BlockchainMainnet(peers)


# ---------------------------------------------------------------- transaction

def test_transaction_hash_covers_contents():
    tx = Transaction('Alice', 'Bob', 10, timestamp=1.0)
    assert tx.tx_hash == tx.compute_hash()
    tx.value = 20
    assert tx.validate() == 'hash does not match contents'


def test_identical_payments_have_different_hashes():
    a = Transaction('Alice', 'Bob', 10)
    time.sleep(0.001)
    b = Transaction('Alice', 'Bob', 10)
    assert a != b


@pytest.mark.parametrize('tx, problem', [
    (Transaction('Alice', 'Bob', -5), 'value must be positive'),
    (Transaction('Alice', 'Bob', 0), 'value must be positive'),
    (Transaction('Alice', 'Alice', 5), 'sender equals recipient'),
    (Transaction('', 'Bob', 5), 'empty address'),
    (Transaction('Alice', 'Bob', 'ten'), 'value is not a number'),
])
def test_invalid_transactions_are_rejected(tx, problem):
    peer = BlockchainPeer('Node')
    assert tx.validate() == problem
    assert peer.add_new_transaction(tx) is False
    assert peer.unconfirmed_transactions == []


def test_mempool_rejects_duplicates():
    peer = BlockchainPeer('Node')
    tx = Transaction('Alice', 'Bob', 5)
    assert peer.add_new_transaction(tx) is True
    assert peer.add_new_transaction(tx) is False
    assert peer.validate_transaction(tx) == 'already in mempool'


# ---------------------------------------------------------------------- block

def test_block_hash_does_not_include_itself():
    peer = BlockchainPeer('Node')
    peer.add_new_transaction(Transaction('Alice', 'Bob', 5))
    block = peer.mine()
    before = block.compute_hash()
    assert block.hash == before
    assert peer.receive_block(block) is None
    assert block.compute_hash() == before


def test_genesis_is_identical_for_every_peer():
    peers, _ = make_network(3)
    assert len({peer.chain[0].hash for peer in peers}) == 1
    assert peers[0].chain[0] is not peers[1].chain[0]


# --------------------------------------------------------------------- mining

def test_mined_block_is_valid_and_confirms_transactions():
    peer = BlockchainPeer('Node')
    tx = Transaction('Alice', 'Bob', 5)
    peer.add_new_transaction(tx)
    block = peer.mine()
    assert BlockchainPeer.is_valid_proof(block, block.hash)
    assert block.hash.startswith('00')
    assert peer.receive_block(block) is None
    assert peer.unconfirmed_transactions == []
    assert tx.tx_hash in peer.confirmed_tx_hashes


def test_mining_with_empty_mempool_returns_none():
    peer = BlockchainPeer('Node')
    assert peer.mine() is None


def test_mining_stops_when_event_is_set():
    peer = BlockchainPeer('Node', hashrate=100)  # slow enough to be interrupted
    peer.add_new_transaction(Transaction('Alice', 'Bob', 5))
    stop = threading.Event()
    stop.set()
    assert peer.mine(stop) is None
    assert peer.mining_status == BlockchainPeer.STOPPED
    assert len(peer.unconfirmed_transactions) == 1


def test_hashrate_limit_is_respected():
    peer = BlockchainPeer('Node', hashrate=2_000)
    peer.add_new_transaction(Transaction('Alice', 'Bob', 5))
    started = time.perf_counter()
    peer.mine()
    elapsed = time.perf_counter() - started
    assert peer.mining_attempts / elapsed <= 2_000 * 1.2


# --------------------------------------------------------------- verification

def test_receive_block_rejects_wrong_previous_hash():
    peers, _ = make_network(2)
    peers[0].add_new_transaction(Transaction('Alice', 'Bob', 5))
    block = peers[0].mine()
    block.previous_hash = 'f' * 64
    assert peers[1].receive_block(block) == 'previous_hash does not match the tip of the chain'
    assert len(peers[1].chain) == 1


def test_receive_block_rejects_bad_proof():
    peers, _ = make_network(2)
    peers[0].add_new_transaction(Transaction('Alice', 'Bob', 5))
    block = peers[0].mine()
    block.nonce += 1  # contents changed, hash no longer matches
    assert peers[1].receive_block(block) == 'invalid proof of work'


def test_receive_block_rejects_replayed_transaction():
    peers, net = make_network(2)
    tx = Transaction('Alice', 'Bob', 5)
    net.add_new_transaction(tx)
    net.run_mining()
    # build a second block that includes the same transaction again
    author = peers[0]
    author.unconfirmed_transactions = [tx]
    block = author.mine()
    problem = peers[1].receive_block(block)
    assert problem == f'transaction {tx.tx_hash[:8]} is a replay'


def test_tampering_breaks_chain_validity():
    peers, net = make_network(1)
    net.add_new_transaction(Transaction('Alice', 'Bob', 5))
    net.run_mining()
    assert BlockchainPeer.check_chain_validity(peers[0].chain)
    peers[0].chain[1].transactions[0].value = 1_000_000
    assert not BlockchainPeer.check_chain_validity(peers[0].chain)


# ------------------------------------------------------------------ network

def test_gossip_reaches_every_peer():
    peers, net = make_network(3)
    accepted = net.add_new_transaction(Transaction('Alice', 'Bob', 5))
    assert all(accepted.values())
    assert [len(p.unconfirmed_transactions) for p in peers] == [1, 1, 1]
    assert len(net.get_pending_txs()) == 1


def test_round_produces_one_block_on_every_peer():
    peers, net = make_network(3)
    net.add_new_transaction(Transaction('Alice', 'Bob', 5))
    result = net.run_mining()
    assert result.winner is not None
    assert result.block.index == 1
    assert all(problem is None for problem in result.accepted.values())
    assert [len(p.chain) for p in peers] == [2, 2, 2]
    assert len({p.last_block.hash for p in peers}) == 1
    assert [len(p.unconfirmed_transactions) for p in peers] == [0, 0, 0]


def test_winner_is_the_first_to_find_a_block():
    found_order = []
    original = BlockchainPeer.proof_of_work

    def recording(self, block, stop=None):
        proof = original(self, block, stop)
        if proof is not None:
            found_order.append(self.peer_name)
        return proof

    BlockchainPeer.proof_of_work = recording
    try:
        for _ in range(10):
            found_order.clear()
            peers, net = make_network(3, hashrate=3_000)
            net.add_new_transaction(Transaction('Alice', 'Bob', 5))
            result = net.run_mining()
            assert result.winner.peer_name == found_order[0]
    finally:
        BlockchainPeer.proof_of_work = original


def test_losers_keep_their_local_transactions():
    peers, net = make_network(3, hashrate=3_000)
    net.add_new_transaction(Transaction('Alice', 'Bob', 5))
    local = Transaction('Carol', 'Dave', 7)
    peers[2].add_new_transaction(local)  # known only to Node-2
    result = net.run_mining()
    if result.winner is peers[2]:
        assert local.tx_hash in peers[2].confirmed_tx_hashes
    else:
        assert peers[2].unconfirmed_transactions == [local]


def test_nothing_to_mine():
    peers, net = make_network(2)
    result = net.run_mining()
    assert result.winner is None
    assert [len(p.chain) for p in peers] == [1, 1]


def test_consensus_replaces_shorter_chain():
    peers, net = make_network(3)
    net.add_new_transaction(Transaction('Alice', 'Bob', 5))
    net.run_mining()
    peers[2].chain = peers[2].chain[:1]  # Node-2 fell behind
    replaced = net.consensus()
    assert replaced == ['Node-2']
    assert len(peers[2].chain) == 2


def test_consensus_replaces_tampered_chain():
    peers, net = make_network(3)
    net.add_new_transaction(Transaction('Alice', 'Bob', 5))
    net.run_mining()
    peers[1].chain[1].transactions[0].value = 1_000_000
    replaced = net.consensus()
    assert replaced == ['Node-1']
    assert BlockchainPeer.check_chain_validity(peers[1].chain)
    assert peers[1].chain[1].transactions[0].value == 5


def test_consensus_keeps_equal_valid_chains():
    peers, net = make_network(3)
    net.add_new_transaction(Transaction('Alice', 'Bob', 5))
    net.run_mining()
    assert net.consensus() == []


def test_get_chain_reports_longest_valid_chain():
    peers, net = make_network(2)
    net.add_new_transaction(Transaction('Alice', 'Bob', 5))
    net.run_mining()
    chain = net.get_chain()
    assert chain['length'] == 2
    assert chain['peers'] == ['Node-0', 'Node-1']
    assert chain['current_mainnet_peer_name'] in chain['peers']
