# Tracker Studio

Open `index.html` in Chrome or Edge on Windows. Connect and power on the tracker, close other serial tools, click Connect device and choose the tracker configuration port (previously COM10). The browser asks for access to the selected port. Read settings queries the tracker; Save server and Save interval write and read back those two values. Disconnect before opening another serial tool.

This is a local web application: it does not send your tracker information to a web server. The operating system and browser may show an ambiguous port name. Check Device Manager before choosing. The location interval's units and supported range have not been verified. Roaming is not configured by this app: the ZX909 documentation uses SMS, and the ZX910P rejected the read-only USB roaming query. Read-back alone does not verify network connectivity or persistence after a restart.
