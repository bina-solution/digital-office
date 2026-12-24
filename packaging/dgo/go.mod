module github.com/bina-solution/digital-office/packaging/dgo

go 1.27

require (
	github.com/bina-solution/digital-office/apps/dgo-extend/core v0.0.0-00010101000000-000000000000
	github.com/bina-solution/digital-office/apps/phone/core v0.0.0-00010101000000-000000000000
	github.com/bina-solution/digital-office/packaging/trust v0.0.0-00010101000000-000000000000
	github.com/bina-solution/digital-office/platform-base/app-management/core v0.0.0-00010101000000-000000000000
	github.com/bina-solution/digital-office/platform-base/console/core v0.0.0-00010101000000-000000000000
	github.com/bina-solution/digital-office/platform-base/traefik/core v0.0.0-00010101000000-000000000000
	github.com/bina-solution/digital-office/platform/golib v0.0.0-00010101000000-000000000000
)

require (
	github.com/google/btree v1.1.2 // indirect
	github.com/bina-solution/digital-office/apps/dgo-extend/carrier v0.0.0-00010101000000-000000000000 // indirect
	golang.org/x/crypto v0.62.0 // indirect
	golang.org/x/net v0.65.0 // indirect
	golang.org/x/sys v0.51.0 // indirect
	golang.org/x/time v0.7.0 // indirect
	golang.zx2c4.com/wintun v0.0.0-20230126152724-0fa3db229ce2 // indirect
	golang.zx2c4.com/wireguard v0.0.0-20261024220952-b3bc704ef0ee // indirect
	gvisor.dev/gvisor v0.0.0-20250503011706-39ed1f5ac29c // indirect
)

replace github.com/bina-solution/digital-office/packaging/trust => ../trust

// each app's Go lives in the app's own folder (DGO-4043): this module compiles them, and holds none of theirs
replace github.com/bina-solution/digital-office/apps/dgo-extend/core => ../../apps/dgo-extend/core

replace github.com/bina-solution/digital-office/apps/phone/core => ../../apps/phone/core

replace github.com/bina-solution/digital-office/platform-base/app-management/core => ../../platform-base/app-management/core

replace github.com/bina-solution/digital-office/platform-base/console/core => ../../platform-base/console/core

replace github.com/bina-solution/digital-office/platform-base/traefik/core => ../../platform-base/traefik/core

replace github.com/bina-solution/digital-office/platform/golib => ../../platform/golib

// the link's wire (handshake, frames, the door's websocket): one copy, the carrier's, spoken by the phone's
// tunnel too (apps/dgo-extend/core/tunnel, DGO-3686)
replace github.com/bina-solution/digital-office/apps/dgo-extend/carrier => ../../apps/dgo-extend/carrier
