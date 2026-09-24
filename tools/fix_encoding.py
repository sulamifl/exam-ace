# -*- coding: utf-8 -*-
with open('app/web/index.html', 'rb') as f:
    raw = f.read()

# Check for unicode replacement character \xef\xbf\xbd
if b'\xef\xbf\xbd' in raw:
    print('Found replacement character bytes in index.html, replacing with plain double quote...')
    raw = raw.replace(b'\xef\xbf\xbd', b'"')
    with open('app/web/index.html', 'wb') as f:
        f.write(raw)
    print('Replaced successfully.')
else:
    print('No replacement character bytes found.')
