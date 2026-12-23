"""MCP server over stdio. Run: python server.py"""
from typing import Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

import sourcing
import trace_log

mcp = MCPServer("alloy-sourcing")
READ = ToolAnnotations(read_only_hint=True, idempotent_hint=True)


def explain(name, function, **args):
    """Send input errors to the agent. The SDK hides the text of other exceptions."""
    try:
        return trace_log.call("mcp", name, function, args)
    except ValueError as error:
        raise ToolError(str(error)) from error


@mcp.tool(annotations=READ)
def evaluate_alloy(composition: dict[str, float], basis: Literal["atomic", "weight"], build_country: str = "USA",
                   exclude_countries: list[str] | None = None, annual_kg: float | None = None,
                   max_usd_per_kg: float | None = None, own_prices: dict[str, float] | None = None) -> dict[str, Any]:
    """Raw material cost and sourcing for one alloy, for use as one input to a design tradeoff.

    composition maps element symbols to amounts, such as {"Al": 1, "Ti": 1}. basis says whether amounts are atomic or
    weight. exclude_countries removes import sources, such as ["CN"]. own_prices gives your own USD per kg by element.
    A null cost means a metal price is missing, not zero. Prices are yearly import averages, not quotes.
    cost_at_usgs_prices_usd_per_kg is a second estimate: USGS metal prices where they exist, import prices for the rest.
    USGS prices do not depend on the build country or the excluded countries.
    Excludes processing, scrap, labor, tariffs and lab-grade premiums.
    """
    return explain("evaluate_alloy", sourcing.evaluate, composition=composition, basis=basis, build_country=build_country,
                   exclude_countries=exclude_countries, annual_kg=annual_kg, max_usd_per_kg=max_usd_per_kg,
                   own_prices=own_prices)


@mcp.tool(annotations=READ)
def compare_alloys(alloys: list[dict[str, float]], basis: Literal["atomic", "weight"], build_country: str = "USA",
                   exclude_countries: list[str] | None = None, annual_kg: float | None = None,
                   max_usd_per_kg: float | None = None, own_prices: dict[str, float] | None = None) -> dict[str, Any]:
    """Evaluate 1 to 50 alloys with the same settings. Results keep the input order."""
    return {"results": explain("compare_alloys", sourcing.compare, alloys=alloys, basis=basis, build_country=build_country,
                               exclude_countries=exclude_countries, annual_kg=annual_kg,
                               max_usd_per_kg=max_usd_per_kg, own_prices=own_prices)}


if __name__ == "__main__":
    mcp.run()
