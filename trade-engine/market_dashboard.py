import asyncio
import logging
from rich.console import Console
from rich.table import Table
from rich.live import Live
from signalrcore.hub_connection_builder import HubConnectionBuilder

from core.config import Settings
from execution.topstep_client import TopstepClient
from execution.contract_resolver import ContractResolver

state = {
    "MNQ": {"id": "", "last": 0.0, "bid": 0.0, "ask": 0.0, "volume": 0},
    "MES": {"id": "", "last": 0.0, "bid": 0.0, "ask": 0.0, "volume": 0},
}

def generate_table() -> Table:
    table = Table(title="TopstepX Real-Time Market Dashboard", expand=True)
    table.add_column("Symbol", style="cyan", justify="center")
    table.add_column("Contract ID", style="magenta", justify="left")
    table.add_column("Bid", style="green", justify="right")
    table.add_column("Ask", style="red", justify="right")
    table.add_column("Last Traded", style="yellow", justify="right")
    table.add_column("Volume", justify="right")

    for symbol in ["MNQ", "MES"]:
        data = state[symbol]
        table.add_row(
            symbol,
            data["id"],
            f"{data['bid']:.2f}" if data['bid'] else "-",
            f"{data['ask']:.2f}" if data['ask'] else "-",
            f"{data['last']:.2f}" if data['last'] else "-",
            str(data['volume'])
        )
    return table

async def main():
    settings = Settings()
    
    # Instance Topstep client with dry_run=False explicitly so authentication
    # successfully retrieves the actual JWT token payload instead of synthetic mock.
    client = TopstepClient(
        username=settings.PROJECTX_USERNAME,
        api_key=settings.PROJECTX_API_KEY.get_secret_value(),
        base_url=settings.PROJECTX_API_BASE,
        dry_run=False
    )
    
    resolver = ContractResolver(client)
    
    print("Authenticating to TopstepX...")
    token = await client.authenticate()
    
    print("Resolving Front-Month Contracts...")
    mnq = await resolver.resolve("MNQ")
    mes = await resolver.resolve("MES")
    
    state["MNQ"]["id"] = mnq["id"]
    state["MES"]["id"] = mes["id"]
    
    id_to_symbol = {mnq["id"]: "MNQ", mes["id"]: "MES"}
    
    hub_url = f"{settings.PROJECTX_MARKET_HUB}?access_token={token}"
    
    connection = (
        HubConnectionBuilder()
        .with_url(hub_url, options={"skip_negotiation": True})
        .build()
    )
    
    def on_trade(args):
        try:
            payload = args[0]
            cid = payload.get("contractId")
            if cid in id_to_symbol:
                sym = id_to_symbol[cid]
                state[sym]["last"] = payload.get("price", state[sym]["last"])
                state[sym]["volume"] += payload.get("size", 0)
        except Exception:
            pass

    def on_quote(args):
        try:
            payload = args[0]
            cid = payload.get("contractId")
            if cid in id_to_symbol:
                sym = id_to_symbol[cid]
                state[sym]["bid"] = payload.get("bestBid", state[sym]["bid"])
                state[sym]["ask"] = payload.get("bestAsk", state[sym]["ask"])
                state[sym]["last"] = payload.get("lastPrice", state[sym]["last"])
        except Exception:
            pass

    connection.on("GatewayTrade", on_trade)
    connection.on("GatewayQuote", on_quote)
    
    def on_open():
        # Once socket opens, subscribe to both quotes (bid/ask) and trades (last fill)
        connection.send("SubscribeContractQuotes", [mnq["id"]])
        connection.send("SubscribeContractTrades", [mnq["id"]])
        connection.send("SubscribeContractQuotes", [mes["id"]])
        connection.send("SubscribeContractTrades", [mes["id"]])
        
    connection.on_open(on_open)
    connection.on_error(lambda error: print(f"Connection Error: {error}"))
    
    connection.start()
    
    try:
        with Live(generate_table(), refresh_per_second=10) as live:
            while True:
                await asyncio.sleep(0.1)
                live.update(generate_table())
    except KeyboardInterrupt:
        pass
    finally:
        connection.stop()
        await client.close()

if __name__ == "__main__":
    # Suppress heavy background logs so the terminal UI is clean
    logging.getLogger("signalrcore").setLevel(logging.ERROR)
    logging.getLogger("httpx").setLevel(logging.ERROR)
    asyncio.run(main())
