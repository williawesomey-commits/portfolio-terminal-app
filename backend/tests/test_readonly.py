"""Fails if anything under app/ could send IBKR more than a read-only request.

readonly=True does not stop ib_async sending an order: it only skips asking for open orders when
connecting. TWS's own Read-Only setting does stop one, and this test is the other guard. It stops
mistakes, not someone set on hiding a call from it.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest
from ib_async import IB

APP = Path(__file__).parents[1] / "app"
BROKER_FILE = APP / "broker" / "ibkr.py"

APPROVED_CALLS = frozenset(
    {
        "accountValues",
        "cancelHistoricalData",
        "cancelMktData",
        "cancelPnL",
        "cancelPnLSingle",
        "connect",
        "disconnect",
        "isConnected",
        "managedAccounts",
        "portfolio",
        "qualifyContracts",
        "reqAccountUpdates",
        "reqConfigAsync",
        "reqContractDetails",
        "reqExecutions",
        "reqHeadTimeStamp",
        "reqHistoricalData",
        "reqMarketDataType",
        "reqMktData",
        "reqOptionStrikes",
        "reqPnL",
        "reqPnLSingle",
        "reqPositions",
        "reqSecDefOptParams",
        "run",
        "waitOnUpdate",
    }
)
# Settings and one event: read or set, never called.
APPROVED_SETTINGS = frozenset({"RaiseRequestErrors", "RequestTimeout", "errorEvent"})
# Parts of ib_async that ibkr.py may name for one thing only: util.globalErrorEvent.
SIGNAL_MODULES = frozenset({"util", "wrapper"})
SIGNAL = "globalErrorEvent"
APPROVED_IMPORTS = frozenset(
    {
        "ContFuture",
        "Contract",
        "ExecutionFilter",  # only search settings, such as dates; it sends nothing
        "Fill",
        "Forex",
        "IB",
        "Option",
        "PortfolioItem",
        "Position",
        "RequestError",
        "StartupFetchNONE",
        "Stock",
        "Ticker",
        *SIGNAL_MODULES,
    }
)
# Anything containing one of these, so the Async versions count too.
FORBIDDEN = frozenset(
    {
        "cancelOrder",
        "exerciseOptions",
        "placeOrder",
        "replaceFA",
        "reqGlobalCancel",
        "sendMsg",
        "sendProto",
        "updateConfig",
        "whatIfOrder",
    }
)
# Ways to reach something without writing its name where this test can see it.
HIDING = frozenset(
    {
        "__builtins__",
        "__dict__",
        "__getattribute__",
        "__import__",
        "attrgetter",
        "builtins",
        "eval",
        "exec",
        "globals",
        "import_module",
        "importlib",
        "locals",
        "methodcaller",
        "modules",
        "vars",
    }
)
# The connection behind the IB object, which can send anything.
INTERNALS = frozenset({"client", "wrapper"})

# The one place an IB may be made or stored: these exact lines, in Broker.__init__.
INIT_ARGUMENTS = "self, ib: IB | None=None"
INIT_LINE = "self._ib = ib if ib is not None else IB()"


def the_one_ib(tree: ast.Module) -> set[ast.AST]:
    """The parts of ibkr.py that may name IB."""
    allowed: set[ast.AST] = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "ib_async":
            allowed.update(node.names)
        if not (isinstance(node, ast.ClassDef) and node.name == "Broker"):
            continue
        for method in node.body:
            if isinstance(method, ast.FunctionDef) and method.name == "__init__":
                for part in (method.args, *method.body):
                    if ast.unparse(part) in (INIT_ARGUMENTS, INIT_LINE):
                        allowed.update(ast.walk(part))
    return allowed


def the_one_signal(tree: ast.Module) -> set[ast.AST]:
    """The parts of ibkr.py that may name util and wrapper."""
    allowed: set[ast.AST] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "ib_async":
            allowed.update(node.names)
        if isinstance(node, ast.Attribute) and node.attr == SIGNAL:
            if isinstance(node.value, ast.Name):
                allowed.add(node.value)
    return allowed


def words(node: ast.AST) -> Iterator[str]:
    """Every name or piece of text held by the node itself, whatever kind of node it is."""
    for _, value in ast.iter_fields(node):
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, str):
                yield item


def scan(source: str, is_broker_file: bool) -> tuple[list[str], set[str]]:
    """Problems found in the source, and the IB calls it makes."""
    tree = ast.parse(source)
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    allowed = the_one_ib(tree) if is_broker_file else set()
    signal = the_one_signal(tree) if is_broker_file else set()
    problems: list[str] = []
    calls: set[str] = set()

    def report(node: ast.AST, problem: str) -> None:
        problems.append(f"line {getattr(node, 'lineno', '?')}: {problem}")

    def called(node: ast.AST) -> ast.Call | None:
        """The call this is the function of, if any."""
        call = parent.get(node)
        return call if isinstance(call, ast.Call) and call.func is node else None

    def check_import(node: ast.Import | ast.ImportFrom) -> None:
        module = (getattr(node, "module", None) or "").split(".")
        for a in node.names:
            if a.name == "*":
                report(node, "import * hides what is imported")
            if isinstance(node, ast.Import):
                if a.name.split(".")[0] == "ib_async":
                    report(node, "import names from ib_async, not the module")
            elif module[0] == "ib_async":
                if not is_broker_file:
                    report(node, "ib_async is imported outside ibkr.py")
                elif len(module) > 1:
                    report(node, f"{node.module} is internal to ib_async")
                if a.name not in APPROVED_IMPORTS:
                    report(node, f"{a.name} is not an approved import")
                if a.asname:
                    report(node, f"{a.name} is renamed")
            elif module[-1] == "ibkr" and a.name in APPROVED_IMPORTS:
                report(node, f"{a.name} is ib_async's, and only ibkr.py may use that")

    def check_ib(node: ast.AST) -> None:
        """self._ib may only be used for an approved call or setting, in ibkr.py."""
        use = parent.get(node)
        on_self = isinstance(node, ast.Attribute) and getattr(node.value, "id", None) == "self"
        if not (is_broker_file and on_self and isinstance(use, ast.Attribute)):
            report(node, "the IB object is stored, passed around or used elsewhere")
        elif called(use):
            calls.add(use.attr)
            if use.attr not in APPROVED_CALLS:
                report(node, f"{use.attr} is not an approved call")
        elif use.attr not in APPROVED_SETTINGS:
            report(node, f"{use.attr} is not an approved setting")

    def check_connect(node: ast.Attribute) -> None:
        """Broker.connect is read-only inside, so only it may be called without saying so."""
        call = called(node)
        read_only = call is not None and any(
            k.arg == "readonly" and getattr(k.value, "value", None) is True for k in call.keywords
        )
        on_broker = not is_broker_file and getattr(node.value, "id", None) == "broker"
        if not (read_only or (call and on_broker)):
            report(node, "connect without readonly=True")
        if is_broker_file and call and not isinstance(parent[call], ast.Expr):
            report(node, "connect returns the IB object, so its result may not be used")

    for node in ast.walk(tree):
        for word in words(node):
            parts = set(word.split("."))
            if any(name in word for name in FORBIDDEN):
                report(node, f"{word} can change an order or a setting")
            if hiding := parts & HIDING:
                report(node, f"{hiding.pop()} hides what is used")
            if (module := parts & SIGNAL_MODULES) and node not in signal:
                report(node, f"{module.pop()} may only be used for {SIGNAL}, in ibkr.py")
            if node not in allowed:
                if parts & {"IB", "ib"}:
                    report(node, "an IB is named outside its one line in Broker.__init__")
                if "_ib" in parts:
                    check_ib(node)

        if isinstance(node, ast.Import | ast.ImportFrom):
            check_import(node)
        if isinstance(node, ast.Attribute):
            if node.attr in INTERNALS:
                report(node, f"{node.attr} is the connection behind the IB object")
            if node.attr == "connect":
                check_connect(node)
        if isinstance(node, ast.Name) and node.id in {"getattr", "setattr", "delattr"}:
            call = called(node)
            name = call.args[1] if call and len(call.args) > 1 else None
            if not isinstance(name, ast.Constant) or name.value in {*INTERNALS, "connect"}:
                report(node, f"{node.id} hides what is used")
    return problems, calls


@pytest.mark.parametrize("path", sorted(APP.rglob("*.py")), ids=lambda p: str(p.relative_to(APP)))
def test_app_only_reads(path):
    problems, _ = scan(path.read_text(), is_broker_file=path == BROKER_FILE)
    assert problems == []


def test_the_scanner_sees_the_real_calls():
    _, calls = scan(BROKER_FILE.read_text(), is_broker_file=True)
    assert calls == APPROVED_CALLS  # an unused approval should be removed


def test_approved_names_exist():
    assert all(callable(getattr(IB, name)) for name in APPROVED_CALLS)


@pytest.mark.parametrize(
    "planted",
    [
        "self._ib.placeOrder(contract, order)",
        "self._ib.cancelOrder(order)",
        "self._ib.whatIfOrder(contract, order)",
        "self._ib.client.placeOrder(1, contract, order)",
        "self._ib.client.sendMsg(b'')",
        "send = self._ib.placeOrder",
        "alias = self._ib",
        "ask = self._ib.reqPositions",
        "helper(self._ib)",
        "getattr(self._ib, name)()",
        "getattr(thing, 'placeOrder')()",
        "other = IB()",
        "self._ib.connect('127.0.0.1', 7496, clientId=17)",
        "self._ib.connect('127.0.0.1', 7496, clientId=17, readonly=False)",
        "self._ib.reqAutoOpenOrders(True)",
        # connect hands back the IB itself
        "raw = self._ib.connect('h', 1, clientId=17, readonly=True)\nraw.reqAutoOpenOrders(True)",
        "self._ib.connect('h', 1, clientId=17, readonly=True).reqAutoOpenOrders(True)",
        "ib.reqGlobalCancel()",
        "import ib_async",
        "from ib_async import MarketOrder",
        "from ib_async.client import Client",
        "eval('anything')",
        # another way to the IB class, or to a second IB
        "from ib_async import Stock as Harmless",
        "from ib_async.contract import Stock",
        "from ib_async import *",
        "from somewhere import IB",
        "raw = ibkr.IB()",
        "Raw = IB",
        "class Mine(IB): pass",
        "self._ib = IB()",
        "self._ib = (raw := IB())",
        "self._ib = keep(IB())",
        "self._ib = conn",
        "self._ib = ib if ib is not None else IB()",  # only Broker.__init__ may say this
        "class Broker:\n    def __init__(self, ib: IB | None = None, raw=IB()): pass",
        "class Broker:\n    def __init__(self, ib):\n        self.spare = ib",
        "def hold(ib): pass",
        "Broker(ib=raw)",
        # any other object being connected
        "raw.connect('127.0.0.1', 7496)",
        "raw.connect('127.0.0.1', 7496, readonly=False)",
        "broker.connect('127.0.0.1', 7496)",  # only outside this file is that a Broker
        "go = raw.connect",
        # reaching the connection behind the IB object
        "raw.client.send(3, 1)",
        "ticker.wrapper",
        "getattr(raw, 'client')",
        "getattr(raw, 'connect')('127.0.0.1', 7496)",
        "other._ib.reqPositions()",
        "getattr(self, '_ib')",
        "match broker:\n    case Broker(_ib=raw): pass",
        # hiding a name
        "getattr(raw, 'place' + 'Order')",
        "setattr(raw, name, 1)",
        "look = getattr",
        "vars(broker)",
        "self.__dict__",
        "sys.modules",
        "import importlib",
        "from importlib.util import find_spec",
        "x.import_module('ib_async')",
        "__import__('ib_async')",
        "x.exec('anything')",
        "globals()",
        # order calls that don't have "placeOrder" in their name
        "raw.whatIfOrderAsync(contract, order)",
        "raw.updateConfigAsync()",
        "raw.sendMsg(b'')",
        "raw.sendProto(3, b'')",
        # the two ib_async modules used for one signal, used for anything else
        "wrapper.Wrapper",
        "util.run",
        "util.run(raw.anything())",
        "wrapper.Wrapper(raw).ib",
        "u = util",
        "helper(wrapper)",
        "util = raw",
        "def hold(wrapper): pass",
        "getattr(util, 'run')",
        "getattr(ibkr, 'util')",
        "ibkr.util.run",
        "self.wrapper.globalErrorEvent",
        "wrapper.IB.globalErrorEvent",
        "raw.util.globalErrorEvent",
        "util.globalErrorEvent.connect(listener)",
        "from ib_async import util as u",
        "from ib_async import wrapper as w",
        "from ib_async.util import run",
        "from ib_async.wrapper import Wrapper",
        "match thing:\n    case Thing(util=raw): pass",
    ],
)
def test_the_scanner_catches_planted_code(planted):
    problems, _ = scan(planted, is_broker_file=True)
    assert problems


@pytest.mark.parametrize(
    "planted",
    [
        "from ib_async import Stock",
        "import ib_async.ib",
        "broker._ib.reqPositions()",
        "self._ib.reqPositions()",
        "x.exerciseOptions()",
        "raw = ibkr.IB()",
        "raw.connect('127.0.0.1', 7496, clientId=3)",
        "from app.broker.ibkr import IB",
        "from app.broker.ibkr import Stock",
        "from .broker.ibkr import Stock",
        "from app.broker.ibkr import *",
        "from ib_async import IB",
        "from ib_async import util",
        "from app.broker.ibkr import util",
        "from app.broker.ibkr import wrapper",
        "ibkr.util.run",
        "ibkr.wrapper.Wrapper",
        "util.globalErrorEvent = mine",
    ],
)
def test_the_scanner_catches_use_outside_the_broker_file(planted):
    problems, _ = scan(planted, is_broker_file=False)
    assert problems


GOOD_BROKER_FILE = """
import re
from ib_async import IB, Stock, util, wrapper

util.globalErrorEvent = wrapper.globalErrorEvent = OwnSignal()

class Broker:
    def __init__(self, ib: IB | None = None) -> None:
        self._ib = ib if ib is not None else IB()
        self._ib.RaiseRequestErrors = True
        self._ib.errorEvent += self._note_error

    def connect(self):
        self._ib.connect("127.0.0.1", 7496, clientId=17, readonly=True)
        return re.compile("x"), self._client, getattr(self, "timeout", 5), self._ib.reqPositions()
"""


def test_the_scanner_allows_read_only_code():
    assert scan(GOOD_BROKER_FILE, is_broker_file=True) == ([], {"connect", "reqPositions"})
    outside = "from app.broker.ibkr import Broker, contract_for\nbroker = Broker()\nbroker.connect()"
    assert scan(outside, is_broker_file=False)[0] == []
