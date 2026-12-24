module github.com/bina-solution/digital-office/platform-base/app-management/core

go 1.27

require (
	github.com/bina-solution/digital-office/platform-base/traefik/core v0.0.0-00010101000000-000000000000
	github.com/bina-solution/digital-office/platform/golib v0.0.0-00010101000000-000000000000
)

replace github.com/bina-solution/digital-office/platform-base/traefik/core => ../../traefik/core

replace github.com/bina-solution/digital-office/platform/golib => ../../../platform/golib
