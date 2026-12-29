// one module for the app's Go: core/ is the engine on every system, android/ what only a phone needs (its machine, and
// the permissions the machine asks for)
module github.com/bina-solution/digital-office/platform-base/containers

go 1.27

require github.com/bina-solution/digital-office/platform-base/app-management/core v0.0.0-00010101000000-000000000000

require (
	github.com/bina-solution/digital-office/platform-base/traefik/core v0.0.0-00010101000000-000000000000 // indirect
	github.com/bina-solution/digital-office/platform/golib v0.0.0-00010101000000-000000000000 // indirect
)

replace github.com/bina-solution/digital-office/platform-base/app-management/core => ../app-management/core

replace github.com/bina-solution/digital-office/platform-base/traefik/core => ../traefik/core

replace github.com/bina-solution/digital-office/platform/golib => ../../platform/golib
