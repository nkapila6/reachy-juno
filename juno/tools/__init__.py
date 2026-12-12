# Every tool Juno can call, in one place for agent.py. Every mode gets all of them.
from juno.tools import browser, search

SCHEMAS = browser.SCHEMAS + search.SCHEMAS
TOOLS = {**browser.TOOLS, **search.TOOLS}
