// Package join is the phone's half of dgo-extend's join (apps/dgo-extend/join_api.py `Joiner`,
// DGO-2687 S2): an office that can only DIAL — a phone on mobile data, behind any Wi-Fi — asks the hub's
// door to join the herd, a person approves it on the hub's «הרחבת הלשכה», and the phone opens the host's
// sealed reply into a paired record. Nothing here is new on the wire: the offer is pairing.py's DGOPAIR1,
// the reply its DGOPAIRR1, the proof and the poll join_api.py's, and an oracle test runs this code against
// the Python host itself. All of it is Go's standard library (X25519, Ed25519, HKDF-SHA256, AES-256-CTR +
// HMAC-SHA256), so the phone's core joins with no new dependency.
//
// What it is NOT yet: the tunnel. A joined phone holds its record and its link token; carrying datagrams
// over the door (wireguard-go in userspace) is the next slice (S3), and the screen says so.
package join

import (
	"bytes"
	"crypto/aes"
	"crypto/cipher"
	"crypto/ecdh"
	"crypto/ed25519"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf16"
)

const (
	offerPrefix  = "DGOPAIR1:"  // pairing.PREFIX
	replyPrefix  = "DGOPAIRR1:" // pairing.REPLY_PREFIX
	proofContext = "dgo-join/1 offer\n"
	sealInfo     = "dgo-pairing-v1"
	// OfferTTL is how long an offer lives (pairing.OFFER_TTL); the host refuses one that says longer.
	OfferTTL = 600
)

var (
	officeRE = regexp.MustCompile(`^[a-z][a-z0-9-]{1,30}$`) // pairing.OFFICE_RE
	keyRE    = regexp.MustCompile(`^[A-Za-z0-9+/]{43}=$`)   // join_api.KEY_RE
	fpRE     = regexp.MustCompile(`^[0-9A-F]{4}(-[0-9A-F]{4}){3}$`)
	// the DER wrappers openssl puts around a raw 32-byte key (pairing.py keeps keys in that shape on the wire)
	x25519SPKI = []byte{0x30, 0x2a, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x6e, 0x03, 0x21, 0x00}
)

// Identity is this office's two keys: Ed25519 (who it is) and WireGuard's X25519 (its tunnel), as
// identity.py mints them. Kept 0600 beside the core's other state; the private halves never leave it.
type Identity struct {
	Ed25519 ed25519.PrivateKey
	WG      *ecdh.PrivateKey
}

type identityFile struct {
	Ed25519 string `json:"ed25519_seed"`
	WG      string `json:"wg_private"`
}

// Public is the identity as it crosses the wire (pair_api._public): the three fields, nothing else.
type Public struct {
	Ed25519     string `json:"ed25519"`
	WG          string `json:"wg"`
	Fingerprint string `json:"fingerprint"`
}

// LoadOrMint reads the identity at path, or mints one there. A file that is there but unreadable is an
// error, never a new identity: a second key under the same office id is a different office to the herd.
func LoadOrMint(path string) (*Identity, error) {
	raw, err := os.ReadFile(path)
	if err == nil {
		var f identityFile
		if err := json.Unmarshal(raw, &f); err != nil {
			return nil, fmt.Errorf("the office's identity (%s) is not readable: %w", path, err)
		}
		seed, e1 := base64.StdEncoding.DecodeString(f.Ed25519)
		wg, e2 := base64.StdEncoding.DecodeString(f.WG)
		if e1 != nil || e2 != nil || len(seed) != ed25519.SeedSize || len(wg) != 32 {
			return nil, fmt.Errorf("the office's identity (%s) is not two 32-byte keys", path)
		}
		k, err := ecdh.X25519().NewPrivateKey(wg)
		if err != nil {
			return nil, err
		}
		return &Identity{Ed25519: ed25519.NewKeyFromSeed(seed), WG: k}, nil
	}
	if !errors.Is(err, os.ErrNotExist) {
		return nil, err
	}
	seed := make([]byte, ed25519.SeedSize)
	wg := make([]byte, 32)
	if _, err := rand.Read(seed); err != nil {
		return nil, err
	}
	if _, err := rand.Read(wg); err != nil {
		return nil, err
	}
	wg[0] &= 248 // clamped as `wg genkey` writes it, so wireguard-go reads the same key
	wg[31] = wg[31]&127 | 64
	k, err := ecdh.X25519().NewPrivateKey(wg)
	if err != nil {
		return nil, err
	}
	doc, _ := json.Marshal(identityFile{base64.StdEncoding.EncodeToString(seed), base64.StdEncoding.EncodeToString(wg)})
	if err := writePrivate(path, doc); err != nil {
		return nil, err
	}
	return &Identity{Ed25519: ed25519.NewKeyFromSeed(seed), WG: k}, nil
}

// Public is what an offer names and a fingerprint is computed from.
func (id *Identity) Public() Public {
	ed := base64.StdEncoding.EncodeToString(id.Ed25519.Public().(ed25519.PublicKey))
	wg := base64.StdEncoding.EncodeToString(id.WG.PublicKey().Bytes())
	return Public{Ed25519: ed, WG: wg, Fingerprint: Fingerprint(ed, wg)}
}

// Fingerprint is identity.py's rule: SHA-256 of the two public keys' base64, its first 16 hex digits in
// four groups — what two screens compare out loud.
func Fingerprint(ed, wg string) string {
	sum := sha256.Sum256([]byte(ed + wg))
	h := strings.ToUpper(hex.EncodeToString(sum[:]))
	return h[0:4] + "-" + h[4:8] + "-" + h[8:12] + "-" + h[12:16]
}

// Offer is one minted offer: its text (what is sent), its id, and the ephemeral private key the reply is
// sealed to, which never leaves this process (pairing.new_offer returns it apart for the same reason).
type Offer struct {
	ID        string
	Text      string
	Office    string
	Ed25519   string // the identity key it names: the SAS and the grant are checked against it
	ExpiresAt int64
	eph       *ecdh.PrivateKey
}

// NewOffer is pairing.new_offer + pair_api.offer for an office with no listen address: no endpoints, and the
// slots its pairs already hold. `direction` is what this office asks for (use|serve|both).
func NewOffer(office, label, direction string, usedSlots []int, id *Identity, now time.Time) (*Offer, error) {
	if !officeRE.MatchString(office) {
		return nil, fmt.Errorf("the office id %q cannot pair (pairing.OFFICE_RE)", office)
	}
	eph, err := ecdh.X25519().GenerateKey(rand.Reader)
	if err != nil {
		return nil, err
	}
	oid := make([]byte, 16)
	if _, err := rand.Read(oid); err != nil {
		return nil, err
	}
	pub := id.Public()
	if label == "" {
		label = office
	}
	if r := []rune(label); len(r) > 60 {
		label = string(r[:60])
	}
	doc := map[string]any{
		"v": 1, "offer_id": hex.EncodeToString(oid), "office": office,
		"identity":   pub,
		"ephemeral":  base64.StdEncoding.EncodeToString(append(append([]byte{}, x25519SPKI...), eph.PublicKey().Bytes()...)),
		"endpoints":  []string{},
		"created_at": now.Unix(), "expires_at": now.Unix() + OfferTTL,
		"label": label, "used_slots": usedSlots,
	}
	if usedSlots == nil {
		doc["used_slots"] = []int{}
	}
	if direction == "use" || direction == "serve" || direction == "both" {
		doc["direction"] = direction
	}
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf) // a map's keys come out sorted, as json.dumps(sort_keys=True) writes them
	enc.SetEscapeHTML(false)
	if err := enc.Encode(doc); err != nil {
		return nil, err
	}
	body := base64.URLEncoding.EncodeToString(bytes.TrimRight(buf.Bytes(), "\n"))
	return &Offer{ID: doc["offer_id"].(string), Text: offerPrefix + strings.TrimRight(body, "="), Office: office,
		Ed25519: pub.Ed25519, ExpiresAt: now.Unix() + OfferTTL, eph: eph}, nil
}

// Proof is join_api.prove_offer: the office signs its own offer with the identity key the offer names, so a
// party in the middle can put neither its ephemeral key nor its WireGuard key under this office's name.
func (id *Identity) Proof(offerText string) string {
	return base64.StdEncoding.EncodeToString(ed25519.Sign(id.Ed25519, []byte(proofContext+offerText)))
}

// ErrPin is a reply from another office than the one the declaration pins: a proxy in the middle, or a
// host that changed its keys. Nothing is written.
var ErrPin = errors.New("the reply is signed by another identity than the one the declaration pins — nothing was written")

// Grant is the host's sealed answer, opened and checked (pairing.accept's `grant`).
type Grant struct {
	OfferID     string         `json:"offer_id"`
	Joiner      string         `json:"joiner"`
	Host        string         `json:"host"`
	Direction   string         `json:"direction"`
	Token       string         `json:"token"`
	HostEd25519 string         `json:"host_ed25519"`
	HostWG      string         `json:"host_wg"`
	Label       string         `json:"label"`
	Tunnel      map[string]any `json:"tunnel"`
}

// Reply is what OpenReply returns: the grant, the host's public identity, and the six digits both sides
// computed (shown, never needed: a join has nobody comparing them, so the host's WireGuard key is bound
// inside what it signed instead — pairing.open_reply's require_wg).
type Reply struct {
	Grant Grant
	Host  Public
	Code  string
}

// OpenReply is pairing.parse_reply + join_api's pin + pairing.open_reply(require_wg=True) + the checks of
// pair_api.offer_reply, in pairing.py's order — the order is the security property: the signature first,
// then the seal's MAC, then what the grant names.
func (o *Offer) OpenReply(text, pin string, now time.Time) (*Reply, error) {
	doc, err := parseReply(text)
	if err != nil {
		return nil, err
	}
	var host Public
	if b, ok := doc["identity"].(map[string]any); ok {
		host = Public{Ed25519: str(b["ed25519"]), WG: str(b["wg"]), Fingerprint: str(b["fingerprint"])}
	}
	if !PinHolds(pin, host) {
		return nil, fmt.Errorf("%w (it is %s)", ErrPin, Fingerprint(host.Ed25519, host.WG))
	}
	if now.Unix() > o.ExpiresAt {
		return nil, errors.New("the offer expired — an old pairing cannot be completed")
	}
	if str(doc["offer_id"]) != o.ID {
		return nil, errors.New("the reply belongs to another offer")
	}
	sealed, _ := doc["sealed"].(map[string]any)
	sig, e1 := base64.StdEncoding.DecodeString(str(doc["sig"]))
	eph, e2 := base64.StdEncoding.DecodeString(str(doc["ephemeral"]))
	hostKey, e3 := base64.StdEncoding.DecodeString(host.Ed25519)
	if e1 != nil || e2 != nil || e3 != nil || len(hostKey) != ed25519.PublicKeySize || sealed == nil {
		return nil, errors.New("the reply is damaged (its signature, ephemeral key or identity is not readable)")
	}
	signed, err := pyDumps(sealed)
	if err != nil {
		return nil, err
	}
	if !ed25519.Verify(ed25519.PublicKey(hostKey), signed, sig) {
		return nil, errors.New("the signature on the reply is not the office's that shows it — the pairing is cancelled")
	}
	if len(eph) != len(x25519SPKI)+32 || !bytes.Equal(eph[:len(x25519SPKI)], x25519SPKI) {
		return nil, errors.New("the host's ephemeral key is not an X25519 key")
	}
	peer, err := ecdh.X25519().NewPublicKey(eph[len(x25519SPKI):])
	if err != nil {
		return nil, err
	}
	shared, err := o.eph.ECDH(peer)
	if err != nil {
		return nil, err
	}
	code := sas(shared, o.Ed25519, host.Ed25519)
	if hs := doc["host_sas"]; hs != nil && str(hs) != "" && str(hs) != code {
		return nil, errors.New("the host showed another code — somebody is in the middle; the pairing is cancelled")
	}
	plain, err := openSealed(shared, []byte(o.ID), sealed)
	if err != nil {
		return nil, err
	}
	var g Grant
	if err := json.Unmarshal(plain, &g); err != nil {
		return nil, fmt.Errorf("the opened grant is not readable: %w", err)
	}
	switch {
	case g.OfferID != o.ID:
		return nil, errors.New("the opened grant is not this offer's")
	case g.HostEd25519 != "" && g.HostEd25519 != host.Ed25519:
		return nil, errors.New("the identity in the reply is not the one that signed the grant — the pairing is cancelled")
	case g.HostWG == "":
		return nil, errors.New("the reply does not bind the host's WireGuard key — the pairing is cancelled")
	case g.HostWG != host.WG:
		return nil, errors.New("the WireGuard key in the reply is not the key the host signed — somebody is in the middle")
	case g.Joiner != o.Office:
		return nil, errors.New("the reply was written for another office")
	case !officeRE.MatchString(g.Host):
		return nil, errors.New("the host's office id in the reply is not valid")
	case g.Token == "":
		return nil, errors.New("the grant carries no link token")
	}
	return &Reply{Grant: g, Host: host, Code: code}, nil
}

// PinHolds is join_api.pin_holds: an Ed25519 key is compared whole, a fingerprint as identity.py computes it;
// no pin holds for any office.
func PinHolds(pin string, host Public) bool {
	if pin == "" {
		return true
	}
	if keyRE.MatchString(pin) {
		return subtle.ConstantTimeCompare([]byte(pin), []byte(host.Ed25519)) == 1
	}
	return subtle.ConstantTimeCompare([]byte(strings.ToUpper(pin)), []byte(Fingerprint(host.Ed25519, host.WG))) == 1
}

func parseReply(text string) (map[string]any, error) {
	t := strings.Join(strings.Fields(text), "")
	if !strings.HasPrefix(t, replyPrefix) {
		return nil, fmt.Errorf("this is not a reply — it starts with %s", replyPrefix)
	}
	raw, err := base64.RawURLEncoding.DecodeString(strings.TrimRight(t[len(replyPrefix):], "="))
	if err != nil {
		return nil, errors.New("the reply is not readable (or was cut on the way)")
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber() // `sealed` is signed as Python wrote it: its numbers stay the text they were
	var doc map[string]any
	if err := dec.Decode(&doc); err != nil {
		return nil, errors.New("the reply is not readable (or was cut on the way)")
	}
	for _, f := range []string{"offer_id", "ephemeral", "identity", "sealed", "sig"} {
		if _, ok := doc[f]; !ok {
			return nil, fmt.Errorf("the reply has no %s", f)
		}
	}
	return doc, nil
}

// sas is pairing.sas: order-independent, six digits.
func sas(shared []byte, a, b string) string {
	ids := []string{a, b}
	sort.Strings(ids)
	sum := sha256.Sum256(append(append([]byte{}, shared...), []byte(strings.Join(ids, "|"))...))
	return fmt.Sprintf("%06d", binary.BigEndian.Uint64(sum[:8])%1_000_000)
}

// hkdf is RFC 5869 with SHA-256, as pairing.hkdf (one block is all a 32-byte key needs).
func hkdf(ikm, salt, info []byte) []byte {
	m := hmac.New(sha256.New, salt)
	m.Write(ikm)
	prk := m.Sum(nil)
	m = hmac.New(sha256.New, prk)
	m.Write(info)
	m.Write([]byte{1})
	return m.Sum(nil)
}

// openSealed is pairing.open_sealed: the MAC is checked before anything is decrypted. The AES key is the
// HKDF output's first 16 bytes twice, the MAC key the whole output + "mac" — pairing.seal's choices, kept.
func openSealed(shared, salt []byte, sealed map[string]any) ([]byte, error) {
	key := hkdf(shared, salt, []byte(sealInfo))
	iv, e1 := base64.StdEncoding.DecodeString(str(sealed["iv"]))
	ct, e2 := base64.StdEncoding.DecodeString(str(sealed["ct"]))
	tag, e3 := base64.StdEncoding.DecodeString(str(sealed["tag"]))
	if e1 != nil || e2 != nil || e3 != nil || len(iv) != aes.BlockSize {
		return nil, errors.New("the grant is not readable (missing or damaged fields)")
	}
	m := hmac.New(sha256.New, append(append([]byte{}, key...), "mac"...))
	m.Write(iv)
	m.Write(ct)
	if !hmac.Equal(m.Sum(nil), tag) {
		return nil, errors.New("the grant was changed on the way — its MAC does not match, and the pairing is cancelled")
	}
	block, err := aes.NewCipher(append(append([]byte{}, key[:16]...), key[:16]...))
	if err != nil {
		return nil, err
	}
	out := make([]byte, len(ct))
	cipher.NewCTR(block, iv).XORKeyStream(out, ct) // openssl's -aes-256-ctr: the whole IV is the counter
	return out, nil
}

// pyDumps writes a decoded JSON value exactly as Python's json.dumps(v, sort_keys=True) does — ", " and ": ",
// every non-ASCII character escaped — because that text, not the bytes on the wire, is what the host signed.
func pyDumps(v any) ([]byte, error) {
	var b bytes.Buffer
	var walk func(any) error
	walk = func(v any) error {
		switch x := v.(type) {
		case nil:
			b.WriteString("null")
		case bool:
			b.WriteString(strconv.FormatBool(x))
		case json.Number:
			if _, err := strconv.ParseInt(string(x), 10, 64); err != nil {
				return fmt.Errorf("a signed value holds a number Python would write otherwise: %s", x)
			}
			b.WriteString(string(x))
		case string:
			pyString(&b, x)
		case []any:
			b.WriteByte('[')
			for i, e := range x {
				if i > 0 {
					b.WriteString(", ")
				}
				if err := walk(e); err != nil {
					return err
				}
			}
			b.WriteByte(']')
		case map[string]any:
			keys := make([]string, 0, len(x))
			for k := range x {
				keys = append(keys, k)
			}
			sort.Strings(keys) // UTF-8 byte order is code-point order: Python's sort of str
			b.WriteByte('{')
			for i, k := range keys {
				if i > 0 {
					b.WriteString(", ")
				}
				pyString(&b, k)
				b.WriteString(": ")
				if err := walk(x[k]); err != nil {
					return err
				}
			}
			b.WriteByte('}')
		default:
			return fmt.Errorf("a signed value of type %T", v)
		}
		return nil
	}
	err := walk(v)
	return b.Bytes(), err
}

func pyString(b *bytes.Buffer, s string) {
	b.WriteByte('"')
	for _, r := range s {
		switch r {
		case '"':
			b.WriteString(`\"`)
		case '\\':
			b.WriteString(`\\`)
		case '\n':
			b.WriteString(`\n`)
		case '\r':
			b.WriteString(`\r`)
		case '\t':
			b.WriteString(`\t`)
		case '\b':
			b.WriteString(`\b`)
		case '\f':
			b.WriteString(`\f`)
		default:
			switch {
			case r < 0x20 || (r >= 0x7f && r < 0x10000):
				fmt.Fprintf(b, `\u%04x`, r)
			case r >= 0x10000:
				r1, r2 := utf16.EncodeRune(r)
				fmt.Fprintf(b, `\u%04x\u%04x`, r1, r2)
			default:
				b.WriteRune(r)
			}
		}
	}
	b.WriteByte('"')
}

func str(v any) string {
	switch x := v.(type) {
	case string:
		return x
	case json.Number:
		return string(x)
	case nil:
		return ""
	}
	return fmt.Sprint(v)
}

// writePrivate writes a file whole, 0600, through a temporary beside it: a key or a token half written is
// worse than none.
func writePrivate(path string, data []byte) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(filepath.Dir(path), "."+filepath.Base(path)+".*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	if err := tmp.Chmod(0o600); err != nil {
		tmp.Close()
		return err
	}
	if _, err := tmp.Write(data); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	return os.Rename(tmp.Name(), path)
}
