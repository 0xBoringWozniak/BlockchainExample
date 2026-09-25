"""
Interactive console walkthrough of the toy PoW blockchain.

Shows, round by round: transactions being gossiped and validated, mempools,
the mining race between nodes with different hashrate, the winning block being
announced and verified by every node, and the longest chain rule.

    python example.py                     # run the demo
    python example.py --step              # wait for Enter between stages
    python example.py --rounds 5 --seed 1 # more rounds, reproducible transactions
"""
import argparse
import random
import threading
import time

from typing import List, Optional

from rich import box
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.rule import Rule
from rich.spinner import Spinner
from rich.table import Table
from rich.text import Text

from blockchain import Transaction, BlockchainPeer, BlockchainMainnet, MiningRound


console = Console()

MINERS = [('Node-1', 20_000), ('Node-2', 10_000), ('Node-3', 5_000)]
ACCOUNTS = ['Alice', 'Bob', 'Charlie', 'Dave']
STATUS_STYLE = {
    BlockchainPeer.IDLE: 'dim',
    BlockchainPeer.MINING: 'yellow',
    BlockchainPeer.FOUND: 'bold green',
    BlockchainPeer.STOPPED: 'red',
}


# ------------------------------------------------------------------ helpers

def hash_text(block_hash: Optional[str], length: int = 20) -> Text:
    """
    Render a hash with its leading zeros highlighted.
    """
    if block_hash is None:
        return Text('—', style='dim')
    shown = block_hash if length >= len(block_hash) else block_hash[:length] + '…'
    zeros = len(block_hash) - len(block_hash.lstrip('0'))
    text = Text()
    text.append(shown[:zeros], style='bold green')
    text.append(shown[zeros:], style='dim')
    return text


def ok(message: str = 'ok') -> Text:
    return Text(f'✔ {message}', style='green')


def fail(message: str) -> Text:
    return Text(f'✘ {message}', style='red')


class Demo:
    def __init__(self, rounds: int, step: bool, seed: Optional[int]):
        self.rounds = rounds
        self.step = step
        self.rng = random.Random(seed)
        self.peers = [BlockchainPeer(name, hashrate=rate) for name, rate in MINERS]
        self.mainnet = BlockchainMainnet(self.peers)
        self.wins = {peer.peer_name: 0 for peer in self.peers}
        self.total_attempts = {peer.peer_name: 0 for peer in self.peers}

    def stage(self, title: str) -> None:
        if self.step:
            console.input(Text('\n[Enter] ', style='dim'))
        console.print()
        console.print(Rule(Text(title, style='bold cyan'), style='cyan'))

    # ---------------------------------------------------------------- network

    def show_network(self) -> None:
        self.stage('The network')
        total = sum(rate for _, rate in MINERS)
        table = Table(box=box.SIMPLE_HEAD, show_edge=False)
        table.add_column('node', style='bold')
        table.add_column('hashrate limit', justify='right')
        table.add_column('share of network', justify='right')
        for name, rate in MINERS:
            table.add_row(name, f'{rate:,} H/s', f'{rate / total:.0%}')

        difficulty = BlockchainPeer.difficulty
        expected = 16 ** difficulty
        info = Text()
        info.append(f'difficulty = {difficulty}', style='bold')
        info.append(f'  →  block hash must start with {"0" * difficulty}\n')
        info.append(f'expected attempts per block = 16^{difficulty} = {expected:,}, '
                    f'at {total:,} H/s the network needs about {expected / total:.1f} s per block\n', style='dim')
        info.append('Every node runs in its own thread. The hashrate limit is a sleep that '
                    'simulates weaker and stronger miners on one laptop.', style='dim')
        console.print(Panel(Group(table, info), title='3 mining nodes', border_style='cyan'))

    def show_genesis(self) -> None:
        self.stage('Genesis block')
        genesis = self.peers[0].chain[0]
        table = Table(box=box.SIMPLE_HEAD, show_edge=False)
        table.add_column('node', style='bold')
        table.add_column('height', justify='right')
        table.add_column('genesis hash')
        for peer in self.peers:
            table.add_row(peer.peer_name, str(len(peer.chain)), hash_text(peer.chain[0].hash, 64))
        console.print(Panel(
            Group(self.block_panel(genesis), table),
            title='every node starts from the same deterministic genesis block',
            border_style='cyan'))

    # ----------------------------------------------------------- transactions

    def submit_transactions(self, round_no: int) -> None:
        self.stage(f'Round {round_no}: new transactions are gossiped to the network')
        table = Table(box=box.SIMPLE_HEAD, show_edge=False)
        table.add_column('transaction', no_wrap=True)
        table.add_column('value', justify='right')
        table.add_column('tx_hash', no_wrap=True)
        for peer in self.peers:
            table.add_column(peer.peer_name)
        table.add_column('note', style='dim')

        def submit(tx: Transaction, note: str = '', only: Optional[BlockchainPeer] = None):
            cells = []
            for peer in self.peers:
                if only is not None and peer is not only:
                    cells.append(Text('· not received', style='dim'))
                    continue
                problem = peer.validate_transaction(tx)
                peer.add_new_transaction(tx)
                cells.append(ok('accepted') if problem is None else fail(problem))
            table.add_row(f'{tx.sender_address} → {tx.recipient_address}',
                          str(tx.value), Text(tx.tx_hash[:12] + '…', style='dim'), *cells, note)

        for _ in range(3):
            sender, recipient = self.rng.sample(ACCOUNTS, 2)
            submit(Transaction(sender, recipient, self.rng.randint(1, 500)))

        if round_no == 1:
            submit(Transaction('Mallory', 'Alice', -1_000), note='negative value')
            submit(Transaction('Dave', 'Alice', 7), only=self.peers[-1],
                   note=f'gossip is slow, only {self.peers[-1].peer_name} knows about it')
        else:
            old = self.peers[0].chain[-1].transactions[0]
            submit(old, note=f'copy of a transaction from block #{self.peers[0].chain[-1].index}')

        console.print(table)
        console.print(self.mempool_table(), justify='left')

    def mempool_table(self) -> Table:
        table = Table(box=box.SIMPLE_HEAD, show_edge=False, title='mempools', title_style='bold')
        table.add_column('node', style='bold')
        table.add_column('pending', justify='right')
        table.add_column('transactions')
        for peer in self.peers:
            txs = ', '.join(f'{tx.sender_address}→{tx.recipient_address} {tx.value}'
                            for tx in peer.unconfirmed_transactions) or '—'
            table.add_row(peer.peer_name, str(len(peer.unconfirmed_transactions)), txs)
        return table

    # ----------------------------------------------------------------- mining

    def mining_table(self, elapsed: float) -> Table:
        table = Table(box=box.SIMPLE_HEAD, show_edge=False)
        table.add_column('node', style='bold')
        table.add_column('limit', justify='right')
        table.add_column('attempts', justify='right')
        table.add_column('actual', justify='right')
        table.add_column('status')
        for peer in self.peers:
            status = peer.mining_status
            if status == BlockchainPeer.MINING:
                cell = Spinner('dots', text=Text('mining', style='yellow'))
            elif status == BlockchainPeer.FOUND:
                cell = Text('✔ found a block', style='bold green')
            elif status == BlockchainPeer.STOPPED:
                cell = Text('✘ stopped, somebody was faster', style='red')
            else:
                cell = Text('idle', style='dim')
            rate = peer.mining_attempts / elapsed if elapsed > 0 else 0
            table.add_row(peer.peer_name, f'{peer.hashrate:,} H/s',
                          f'{peer.mining_attempts:,}', f'{rate:,.0f} H/s', cell)
        return table

    def mining_view(self, elapsed: float) -> Group:
        return Group(self.mining_table(elapsed), Text(f'elapsed {elapsed:.2f} s', style='dim'))

    def run_round(self, round_no: int) -> MiningRound:
        self.stage(f'Round {round_no}: mining race')
        box_result: List[MiningRound] = []
        thread = threading.Thread(target=lambda: box_result.append(self.mainnet.run_mining()))
        started = time.perf_counter()
        thread.start()
        with Live(self.mining_view(0), console=console, refresh_per_second=12) as live:
            while thread.is_alive():
                live.update(self.mining_view(time.perf_counter() - started))
                time.sleep(0.05)
            live.update(self.mining_view(box_result[0].elapsed))
        thread.join()
        console.print()
        result = box_result[0]
        for name, attempts in result.attempts.items():
            self.total_attempts[name] += attempts
        return result

    def show_round_result(self, result: MiningRound) -> None:
        if result.winner is None:
            console.print(Panel('nothing to mine', border_style='red'))
            return
        self.wins[result.winner.peer_name] += 1
        block = result.block
        text = Text()
        text.append(f'{result.winner.peer_name}', style='bold green')
        text.append(f' mined block #{block.index} in {result.elapsed:.2f} s '
                    f'after {result.attempts[result.winner.peer_name]:,} attempts\n')
        text.append(f'nonce = {block.nonce:,}\n', style='bold')
        text.append('hash  = ')
        text.append_text(hash_text(block.hash, 64))
        text.append(f'\n{len(block.transactions)} transactions included')
        for name in result.orphaned:
            text.append(f'\n{name} also found a valid block but announced it later: orphaned',
                        style='yellow')
        console.print(Panel(text, title='race result', border_style='green'))

    def show_announcement(self, result: MiningRound) -> None:
        if result.winner is None:
            return
        self.stage(f'Block #{result.block.index} is announced, every node verifies it')
        table = Table(box=box.SIMPLE_HEAD, show_edge=False)
        table.add_column('node', style='bold')
        table.add_column('verification')
        table.add_column('height', justify='right')
        table.add_column('tip of chain')
        table.add_column('mempool left', justify='right')
        for peer in self.peers:
            problem = result.accepted.get(peer.peer_name)
            table.add_row(peer.peer_name,
                          ok('verified') if problem is None else fail(problem),
                          str(len(peer.chain)), hash_text(peer.last_block.hash),
                          str(len(peer.unconfirmed_transactions)))
        console.print(table)

        tips = {peer.last_block.hash for peer in self.peers}
        if len(tips) == 1 and not result.replaced:
            console.print(Text(f'consensus: all {len(self.peers)} nodes agree on the same chain, '
                               f'height {len(self.peers[0].chain)}', style='bold green'))
        else:
            console.print(Text(f'consensus: longest chain rule replaced chains of {result.replaced}',
                               style='bold yellow'))
        kept = [peer for peer in self.peers if peer.unconfirmed_transactions]
        for peer in kept:
            console.print(Text(f'{peer.peer_name} lost the race and keeps '
                               f'{len(peer.unconfirmed_transactions)} transaction(s) for the next block',
                               style='dim'))

    # ---------------------------------------------------------------- summary

    def show_summary(self) -> None:
        self.stage('Summary')
        total_rate = sum(rate for _, rate in MINERS)
        table = Table(box=box.SIMPLE_HEAD, show_edge=False)
        table.add_column('node', style='bold')
        table.add_column('hashrate share', justify='right')
        table.add_column('blocks mined', justify='right')
        table.add_column('share of blocks', justify='right')
        table.add_column('total attempts', justify='right')
        for peer in self.peers:
            share = self.wins[peer.peer_name] / max(1, sum(self.wins.values()))
            table.add_row(peer.peer_name, f'{peer.hashrate / total_rate:.0%}',
                          str(self.wins[peer.peer_name]), f'{share:.0%}',
                          f'{self.total_attempts[peer.peer_name]:,}')
        console.print(table)
        console.print(Text('With more rounds the share of blocks converges to the share of hashrate.',
                           style='dim'))
        self.show_chain(self.peers[0])

    def block_panel(self, block) -> Panel:
        body = Text()
        body.append('hash   ')
        body.append_text(hash_text(block.hash, 64))
        body.append('\nprev   ')
        body.append_text(hash_text(block.previous_hash, 64))
        body.append(f'\nnonce  {block.nonce:,}')
        if block.timestamp:
            body.append(f'\ntime   {time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(block.timestamp))}')
        else:
            body.append('\ntime   0, genesis has no real timestamp', style='dim')
        if block.transactions:
            body.append('\ntxs')
            for tx in block.transactions:
                body.append(f'\n  {tx.sender_address} → {tx.recipient_address}  {tx.value}', style='cyan')
                body.append(f'   {tx.tx_hash[:12]}…', style='dim')
        else:
            body.append('\ntxs    none', style='dim')
        return Panel(body, title=f'block #{block.index}  ·  mined by {block.author}',
                     title_align='left', border_style='blue', expand=False)

    def show_chain(self, peer: BlockchainPeer) -> None:
        console.print()
        console.print(Text(f"chain of {peer.peer_name}, height {len(peer.chain)}", style='bold'))
        for i, block in enumerate(peer.chain):
            if i:
                console.print(Text('        ▲  previous_hash', style='dim'))
            console.print(self.block_panel(block))

    # ------------------------------------------------------------------- main

    def run(self) -> None:
        console.print(Panel(Text('PoW blockchain', justify='center', style='bold'), border_style='cyan'))
        self.show_network()
        self.show_genesis()
        for round_no in range(1, self.rounds + 1):
            self.submit_transactions(round_no)
            result = self.run_round(round_no)
            self.show_round_result(result)
            self.show_announcement(result)
        self.show_summary()
        console.print()


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--rounds', type=int, default=3, help='number of mining rounds (default 3)')
    parser.add_argument('--difficulty', type=int, default=BlockchainPeer.difficulty,
                        help=f'leading hex zeros required (default {BlockchainPeer.difficulty})')
    parser.add_argument('--step', action='store_true', help='wait for Enter between stages')
    parser.add_argument('--seed', type=int, default=None, help='seed for generated transactions')
    return parser.parse_args()


if __name__ == '__main__':
    args = parse_args()
    BlockchainPeer.difficulty = args.difficulty
    try:
        Demo(rounds=args.rounds, step=args.step, seed=args.seed).run()
    except KeyboardInterrupt:
        console.print('\ninterrupted', style='dim')
