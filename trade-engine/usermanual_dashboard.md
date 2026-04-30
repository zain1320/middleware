# TopstepX Market Dashboard User Manual

The Market Dashboard (`market_dashboard.py`) is a standalone terminal application designed to verify your API credentials and test the real-time SignalR Market Hub connection. It streams live Bid, Ask, Last Traded Price, and Volume data for front-month Nasdaq (MNQ) and S&P 500 (MES) micro contracts.

## 1. Prerequisites

Before running the dashboard, ensure you have completed the following:

1. **Virtual Environment**: Your Python virtual environment (`.venv`) must be activated.
2. **Dependencies**: The required packages (including the `rich` UI library) must be installed via `uv pip install -e .` or `pip install -e .`.
3. **Environment File**: You must have a `.env` file in the root directory (copied from `.env.example`).
4. **Credentials**: Your `.env` file must contain your actual Topstep ProjectX credentials:
   ```env
   PROJECTX_USERNAME="your_username_here"
   PROJECTX_API_KEY="your_api_key_here"
   ```

*Note: The dashboard explicitly ignores the `DRY_RUN` setting in your `.env` and connects to the live data feed to verify your credentials actually work.*

## 2. Running the Dashboard

To launch the dashboard, open your terminal, ensure you are in the `trade-engine` directory with your virtual environment activated, and execute:

```bash
python market_dashboard.py
```

## 3. What to Expect

When you run the script, you will see the following sequence:

1. **Authentication**: The script will output `Authenticating to TopstepX...` as it uses your `.env` credentials to request a JWT token.
2. **Contract Resolution**: It will output `Resolving Front-Month Contracts...` as it searches the API for the currently active trading months for MNQ and MES.
3. **Connection**: It connects to the SignalR `Market Hub` using the retrieved token.
4. **The Dashboard**: The terminal will clear and display a visually formatted, continuously updating table.

### The Live Interface

The table will update up to 10 times per second with live market ticks:
- **Symbol & Contract ID**: Displays the root symbol and the exact active contract it resolved (e.g., `CON.F.US.MNQ.M25`).
- **Bid / Ask**: The current best Bid (Green) and best Ask (Red) prices.
- **Last Traded**: The price of the most recent filled trade (Yellow).
- **Volume**: A running sum of the volume traded since you started the script.

## 4. Stopping the Dashboard

To gracefully stop the dashboard and close the WebSocket connection, simply press:
`Ctrl + C` (or `Cmd + C` on Mac) in your terminal.

## 5. Troubleshooting

- **Crash on Startup / Authentication Failed**: Double-check your `PROJECTX_USERNAME` and `PROJECTX_API_KEY` in the `.env` file. 
- **Missing Module 'rich'**: Your virtual environment isn't activated, or the dependencies weren't installed. Run `source .venv/bin/activate` followed by `pip install -e .`.
- **Table Appears but Values stay "-"**: You might be trying to run this outside of standard market hours when no trades or quotes are being emitted by the exchange, or Topstep's practice feed is undergoing weekend maintenance.
