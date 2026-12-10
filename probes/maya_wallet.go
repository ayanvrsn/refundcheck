// Read-only verification of an upstream Sapling refund to a disposable regtest wallet.
// The fixture mnemonic enters only on stdin and is never returned in the report.
package main

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"strings"
	"time"

	"gitlab.com/mayachain/mayanode/chain/zec/go/zec"
)

var hashPattern = regexp.MustCompile(`^[a-fA-F0-9]{64}$`)

type node struct {
	endpoint string
	client   *http.Client
}

func (n node) call(method string, args []any, out any) error {
	data, err := json.Marshal(map[string]any{"jsonrpc": "1.0", "id": "refund-proof", "method": method, "params": args})
	if err != nil {
		return err
	}
	req, err := http.NewRequest("POST", n.endpoint, bytes.NewReader(data))
	if err != nil {
		return errors.New("invalid RPC endpoint")
	}
	req.Header.Set("Content-Type", "application/json")
	if user := os.Getenv("OBSERVER_RPC_USER"); user != "" {
		req.SetBasicAuth(user, os.Getenv("OBSERVER_RPC_PASSWORD"))
	}
	resp, err := n.client.Do(req)
	if err != nil {
		return fmt.Errorf("%s: observer unreachable", method)
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return fmt.Errorf("%s: observer HTTP %d", method, resp.StatusCode)
	}
	var reply struct {
		Result json.RawMessage
		Error  *struct{ Code int }
	}
	if err = json.NewDecoder(io.LimitReader(resp.Body, 16<<20)).Decode(&reply); err != nil {
		return fmt.Errorf("%s: malformed response", method)
	}
	if reply.Error != nil {
		return fmt.Errorf("%s: RPC error %d", method, reply.Error.Code)
	}
	if len(reply.Result) == 0 || string(reply.Result) == "null" {
		return fmt.Errorf("%s: empty result", method)
	}
	return json.Unmarshal(reply.Result, out)
}

// The address already matched librustzcash's full canonical derived address. Decode
// its first 88 payload bits to distinguish multiple receivers belonging to one IVK.
func defaultDiversifier(addr string) ([]byte, error) {
	const alphabet = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
	split := strings.LastIndexByte(addr, '1')
	if split < 0 || !strings.HasPrefix(addr, "zregtestsapling1") {
		return nil, errors.New("expected Sapling regtest receiver")
	}
	bits, n := uint32(0), 0
	var data []byte
	for _, c := range addr[split+1 : len(addr)-6] {
		k := strings.IndexRune(alphabet, c)
		if k < 0 {
			return nil, errors.New("invalid address encoding")
		}
		bits = (bits << 5) | uint32(k)
		n += 5
		if n >= 8 {
			n -= 8
			data = append(data, byte(bits>>n))
		}
	}
	if len(data) != 43 {
		return nil, errors.New("unexpected Sapling address size")
	}
	return data[:11], nil
}

func run() error {
	endpoint := flag.String("rpc", "", "independent Zebra regtest observer URL")
	deposit := flag.String("in", "", "original swap inbound txid")
	outbound := flag.String("out", "", "provider-attributed refund txid")
	address := flag.String("to", "", "expected canonical Sapling refund address")
	amount := flag.Uint64("zats", 0, "provider refund in zatoshis, after gas")
	flag.Parse()
	u, e := url.Parse(*endpoint)
	if e != nil || u.Scheme != "http" || u.User != nil || u.RawQuery != "" || u.Fragment != "" ||
		!net.ParseIP(u.Hostname()).IsLoopback() {
		return errors.New("expected a loopback IP in an HTTP URL without credentials")
	}
	if !hashPattern.MatchString(*outbound) || !hashPattern.MatchString(*deposit) || strings.EqualFold(*deposit, *outbound) || *amount == 0 {
		return errors.New("need distinct inbound/outbound txids and positive refund")
	}
	n := node{*endpoint, &http.Client{
		Transport:     &http.Transport{}, // Never route local credentialed requests through a proxy.
		Timeout:       20 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}}
	var chain struct{ Chain string }
	if e = n.call("getblockchaininfo", []any{}, &chain); e != nil {
		return e
	}
	var genesis string
	if e = n.call("getblockhash", []any{0}, &genesis); e != nil {
		return e
	}
	// Zebra 6 identifies its private Regtest chain as "test". Require its actual genesis.
	if (chain.Chain != "test" && chain.Chain != "regtest") || genesis != "029f11d80ef9765602235e1bc9727e3eb6ba20839319f761fee920d63401e327" {
		return errors.New("only Zcash regtest genesis is accepted")
	}
	type transaction struct {
		Txid, Hex, Blockhash string
		Height               *uint32
		Confirmations        int
		Vin, Vout            []json.RawMessage
		VShieldedOutput      []json.RawMessage
		ValueBalance         json.RawMessage
		ValueBalanceZat      json.RawMessage
	}
	confirmedBlock := func(id string, entry transaction) (uint32, string, error) {
		if !strings.EqualFold(entry.Txid, id) || entry.Confirmations <= 0 {
			return 0, "", errors.New("transaction not confirmed by observer")
		}
		if !hashPattern.MatchString(entry.Blockhash) && entry.Height != nil {
			if err := n.call("getblockhash", []any{*entry.Height}, &entry.Blockhash); err != nil {
				return 0, "", err
			}
		}
		if !hashPattern.MatchString(entry.Blockhash) {
			return 0, "", errors.New("missing transaction block hash")
		}
		var block struct {
			Height        *uint32
			Hash          string
			Confirmations int
			Tx            []string
		}
		if err := n.call("getblock", []any{entry.Blockhash, 1}, &block); err != nil {
			return 0, "", err
		}
		if block.Height == nil || !strings.EqualFold(block.Hash, entry.Blockhash) || block.Confirmations < 1 {
			return 0, "", errors.New("block not on active chain")
		}
		found := 0
		for _, blockID := range block.Tx {
			if strings.EqualFold(blockID, id) {
				found++
			}
		}
		if found != 1 {
			return 0, "", errors.New("transaction not uniquely included in block")
		}
		var canonical string
		if err := n.call("getblockhash", []any{*block.Height}, &canonical); err != nil {
			return 0, "", err
		}
		if !strings.EqualFold(canonical, entry.Blockhash) {
			return 0, "", errors.New("block changed; wait for confirmation")
		}
		return *block.Height, entry.Blockhash, nil
	}
	var tx, inbound transaction
	if e = n.call("getrawtransaction", []any{*deposit, 1}, &inbound); e != nil {
		return e
	}
	depositHeight, _, e := confirmedBlock(*deposit, inbound)
	if e != nil {
		return fmt.Errorf("deposit: %w", e)
	}
	if e = n.call("getrawtransaction", []any{*outbound, 1}, &tx); e != nil {
		return e
	}
	refundHeight, refundBlock, e := confirmedBlock(*outbound, tx)
	if e != nil {
		return fmt.Errorf("refund: %w", e)
	}
	if depositHeight > refundHeight {
		return errors.New("refund predates deposit")
	}
	if tx.Hex == "" {
		if e = n.call("getrawtransaction", []any{*outbound, 0}, &tx.Hex); e != nil {
			return e
		}
	}
	raw, e := hex.DecodeString(tx.Hex)
	if e != nil || len(raw) == 0 {
		return errors.New("raw transaction missing")
	}
	calculated, e := zec.TxidFromRaw(raw)
	if e != nil || !strings.EqualFold(calculated, *outbound) {
		return errors.New("raw refund transaction does not match the provider txid")
	}
	secret, e := io.ReadAll(io.LimitReader(os.Stdin, 1024))
	if e != nil {
		return errors.New("test wallet fixture unavailable")
	}
	phrase := strings.TrimSpace(string(secret))
	wallet, e := zec.DeriveAccountFromMnemonic(phrase, zec.NetworkRegtest)
	if e != nil {
		return errors.New("cannot derive disposable test account")
	}
	if wallet.Sapling != *address {
		return errors.New("order refund receiver differs from local wallet")
	}
	div, e := defaultDiversifier(wallet.Sapling)
	if e != nil {
		return e
	}
	notes, e := zec.DecryptNotesInTx(phrase, zec.NetworkRegtest, raw, refundHeight)
	if e != nil {
		return errors.New("local wallet could not scan raw refund")
	}
	var sum uint64
	matches := 0
	for _, note := range notes {
		if bytes.Equal(note.Diversifier, div) {
			sum += note.Value
			matches++
		}
	}
	if matches == 0 || sum != *amount {
		return errors.New("missing or incorrect recipient amount")
	}
	if tx.Vin == nil || tx.Vout == nil || tx.ValueBalanceZat == nil {
		return errors.New("observer did not return complete public transaction fields")
	}
	type publicOutput struct {
		Index    int     `json:"n"`
		ValueZat *uint64 `json:"valueZat"`
		Script   struct {
			Addresses []string `json:"addresses"`
		} `json:"scriptPubKey"`
	}
	outputs := make([]publicOutput, 0, len(tx.Vout))
	for _, entry := range tx.Vout {
		var o publicOutput
		if err := json.Unmarshal(entry, &o); err != nil || o.ValueZat == nil {
			return errors.New("transparent output value unavailable")
		}
		outputs = append(outputs, o)
	}
	report := map[string]any{
		"network": "zcash-regtest", "deposit_txid": strings.ToLower(*deposit),
		"refund_txid": strings.ToLower(tx.Txid), "block_hash": strings.ToLower(refundBlock),
		"height": refundHeight, "confirmations": tx.Confirmations,
		"expected_address": wallet.Sapling, "received_zat": sum, "decrypted_matching_outputs": matches,
		"receiver_pool": "sapling", "transparent_inputs": len(tx.Vin), "transparent_outputs": len(tx.Vout),
		"vout_details": outputs, "public_sapling_balance_zat": tx.ValueBalanceZat,
	}
	enc := json.NewEncoder(os.Stdout)
	enc.SetIndent("", "  ")
	return enc.Encode(report)
}
func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
