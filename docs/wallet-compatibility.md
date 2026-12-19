# Wallet Receipt Check
Open **Wallets / Кошельки** in the local app, or open `wallet-compatibility.html` directly. It runs offline, with no installation.
Use the documented transaction history of [Zingo PC](https://github.com/zingolabs/zingo-pc)
or the incoming ZEC entry in [Unstoppable Wallet](https://github.com/horizontalsystems/unstoppable-wallet-ios/releases).
The wallet picker supplies instructions only. This is a manual workflow, not a native
import, WalletConnect integration, or attestation; no particular mobile version was tested.
If the wallet does not show the data, leave it blank. No addresses, memos or keys are needed.
The result never shares the original inputs and does not infer shielding or privacy.
Click “Load fictional example” for a mismatch of one zatoshi. Change the wallet amount
to 0.004, then “Compare locally” to see a manual match.
Tests: `node --test test_wallet_check.cjs`. Standalone candidate, not merged.
