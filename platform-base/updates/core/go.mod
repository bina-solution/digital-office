module github.com/bina-solution/digital-office/platform-base/updates/core

go 1.27

require (
	github.com/bina-solution/digital-office/platform-base/updates/core/trust v0.0.0-00010101000000-000000000000
	github.com/bina-solution/digital-office/platform/golib v0.0.0-00010101000000-000000000000
)

// what every binary trusts is a module of its own: the installer's stub is built from it and nothing else
replace github.com/bina-solution/digital-office/platform-base/updates/core/trust => ./trust

replace github.com/bina-solution/digital-office/platform/golib => ../../../platform/golib
