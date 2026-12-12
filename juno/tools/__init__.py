# Every tool Juno can call, in one place for agent.py.
from juno.tools import browser, notes, search

SCHEMAS = browser.SCHEMAS + search.SCHEMAS + notes.SCHEMAS
TOOLS = {**browser.TOOLS, **search.TOOLS, **notes.TOOLS}
