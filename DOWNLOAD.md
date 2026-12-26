# Download · 肯度助手 (Kendu Assistant)

> This download page is provided for the SignPath Foundation open-source code signing application.

**Project**: Kendu Assistant — a local Windows desktop utility for desktop research workflow: institution data collection, announcement text cleaning, call-script management, password vault, and shortcut reference.

**Downloads** (single-file portable exe, no installer, no data upload):

- Latest signed Windows exe:
  - GitHub Release branch: https://raw.githubusercontent.com/77EvenChan/kdzs/release/release/kdzs.exe
  - Gitee Release branch: https://gitee.com/kenduzhushou/kenduzhushou/raw/release/release/kdzs.exe
- Version manifest (SHA256 checksum): https://raw.githubusercontent.com/77EvenChan/kdzs/main/version.json
- Source code: https://github.com/77EvenChan/kdzs · https://gitee.com/kenduzhushou/kenduzhushou

## Code signing

Free code signing for this open-source project is provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).

Once approved, every distributed `肯度助手.exe` is Authenticode-signed with a timestamp by SignPath Foundation. Verify with:

```powershell
Get-AuthenticodeSignature .\肯度助手.exe | Format-List Status, SignerCertificate
```

Expected `Status : Valid`, `SignerCertificate.Subject` containing `SignPath Foundation`.

## Privacy

See [PRIVACY.md](PRIVACY.md). All collected institution data, call scripts, and password records stay on the local machine; the only outbound request is the public version manifest check for updates.
