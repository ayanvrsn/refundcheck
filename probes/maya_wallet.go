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
	if e != nil || u.Scheme != "http" || u.Host == "" || u.User != nil {
		return errors.New("expected local HTTP URL without credentials")
	}
	if !hashPattern.MatchString(*outbound) || !hashPattern.MatchString(*deposit) || strings.EqualFold(*deposit, *outbound) || *amount == 0 {
		return errors.New("need distinct inbound/outbound txids and positive refund")
	}
	n := node{*endpoint, &http.Client{Timeout: 20 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}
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
	var tx struct {
		Txid, Hex, Blockhash string
		Height               *uint32
		Confirmations        int
		Vin, Vout            []json.RawMessage
		VShieldedOutput      []json.RawMessage
		ValueBalance         json.RawMessage
		ValueBalanceZat      json.RawMessage
	}
	if e = n.call("getrawtransaction", []any{*outbound, 1}, &tx); e != nil {
		return e
	}
	if !strings.EqualFold(tx.Txid, *outbound) || tx.Confirmations <= 0 {
		return errors.New("refund not confirmed by observer")
	}
	if !hashPattern.MatchString(tx.Blockhash) && tx.Height != nil {
		if e = n.call("getblockhash", []any{*tx.Height}, &tx.Blockhash); e != nil {
			return e
		}
	}
	if !hashPattern.MatchString(tx.Blockhash) {
		return errors.New("missing refund block hash")
	}
	var block struct {
		Height        *uint32
		Hash          string
		Confirmations int
		Tx            []string
	}
	if e = n.call("getblock", []any{tx.Blockhash, 1}, &block); e != nil {
		return e
	}
	if block.Height == nil || !strings.EqualFold(block.Hash, tx.Blockhash) || block.Confirmations < 1 {
		return errors.New("block not on active chain")
	}
	found := 0
	for _, id := range block.Tx {
		if strings.EqualFold(id, tx.Txid) {
			found++
		}
	}
	if found != 1 {
		return errors.New("refund not uniquely included in block")
	}
	var canonical string
	if e = n.call("getblockhash", []any{*block.Height}, &canonical); e != nil {
		return e
	}
	if !strings.EqualFold(canonical, tx.Blockhash) {
		return errors.New("block changed; wait for confirmation")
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
	notes, e := zec.DecryptNotesInTx(phrase, zec.NetworkRegtest, raw, *block.Height)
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
        Index int `json:"n"`
        ValueZat *uint64 `json:"valueZat"`
        Script struct { Addresses []string `json:"addresses"` } `json:"scriptPubKey"`
    }
    outputs := make([]publicOutput,0,len(tx.Vout))
    for _,entry := range tx.Vout {
        var o publicOutput
        if err:=json.Unmarshal(entry,&o);err!=nil || o.ValueZat==nil{return errors.New("transparent output value unavailable")}
        outputs=append(outputs,o)
    }
    report := map[string]any{
        "network":"zcash-regtest", "deposit_txid":strings.ToLower(*deposit),
        "refund_txid":strings.ToLower(tx.Txid), "block_hash":strings.ToLower(tx.Blockhash),
        "height":*block.Height, "confirmations":block.Confirmations,
        "expected_address":wallet.Sapling, "received_zat":sum, "decrypted_matching_outputs":matches,
        "receiver_pool":"sapling", "transparent_inputs":len(tx.Vin), "transparent_outputs":len(tx.Vout),
        "vout_details":outputs, "public_sapling_balance_zat":tx.ValueBalanceZat,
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
