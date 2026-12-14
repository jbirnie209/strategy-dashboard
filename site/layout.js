// Default colours and layout for everyone. Set from the dashboard: Customise > "Set as default for all devices"
// (pipeline/layout.py writes this line). Settings saved on a device override this.
window.DEFAULT_CUSTOM = {"colors": {"navy": {"--slowdown": "#ff3a30", "--band": "0.21", "--probfill": "0.4", "--growth": "#32c759", "--inflation": "#ffcc02"}}, "blocks": {"Probability bar": false, "Depth gauge": false, "Probability chart": false}, "cards": [{"id": "regimeCard", "show": true, "wide": true}, {"id": "checkCard", "show": true, "wide": true}, {"id": "allocCard", "show": true, "wide": true}, {"id": "indCard", "show": true, "wide": true}, {"id": "assetCard", "show": true, "wide": true}, {"id": "riskCard", "show": true, "wide": true}, {"id": "perfCard", "show": true, "wide": true}]};
// Address of the Cloudflare Worker that starts a data update (worker/refresh.js). Empty = refresh just reloads.
window.REFRESH_URL = "https://strategy-refresh.j-birnie.workers.dev/";
