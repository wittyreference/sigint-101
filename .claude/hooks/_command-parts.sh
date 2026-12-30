# ABOUTME: Split literal shell commands into words, output targets and working folders.
# ABOUTME: Emit one tagged line per word (q quoted, w bare, o output), d folder and e end.

ff_command_parts() {
    # Encode newlines inside quotes as FS so the caller can read one word per line.
    LC_ALL=C awk '
    function word() {
        if (!started) return
        if (redirect ~ /^<</ && redirect!="<<<") {
            docs[++last]=s
            strip[last]=(redirect=="<<-")
        } else if (redirect ~ /^>/ || redirect=="<>") {
            outputs=outputs "o" s "\n"
        } else if (redirect=="") {
            if (!n && !quoted && (s=="{" || s=="}")) part()
            else if (n || !(s ~ /^(then|else|do|!|time|env|command)$/ || s ~ /^[A-Za-z_][A-Za-z_0-9]*=/)) {
                words[++n]=s
                body=body (quoted?"q":"w") s "\n"
            }
        }
        redirect=s=""; started=quoted=0
    }
    function part(   dir) {
        if (n || outputs!="") printf "d%s\n%s%se\n", cwd,body,outputs
        if (n==2 && words[1]=="cd") {
            dir=words[2]
            if (dir ~ /[$`*?~]/) cwd=""
            else if (dir ~ /^\// || cwd=="") cwd=dir
            else cwd=cwd "/" dir
        }
        n=0; body=outputs=""
    }
    skipping {
        line=$0
        if (strip[first]) sub(/^\t+/,"",line)
        if (line==docs[first] && ++first>last) skipping=0
        next
    }
    BEGIN { first=1 }
    {
        for (i=1;i<=length;i++) {
            c=substr($0,i,1); following=substr($0,i+1,1)
            if (c=="\\" && quote!="\047" && (quote=="" || following ~ /["\\$`]/)) {
                if (following=="") next
                s=s following; started=1; i++
            } else if (quote!="") {
                if (c==quote) quote=""
                else s=s c
            } else if (c=="\047" || c=="\"") {
                quote=c; started=quoted=1
            } else if (c=="#" && !started) break
            else if (c ~ /[ \t]/) word()
            else if (c ~ /[<>]/) {
                if (s ~ /^[0-9]+$/ && !quoted) { s=""; started=0 }
                word()
                redirect=c
                while (substr($0,i+1,1) ~ /[<>&|]/) redirect=redirect substr($0,++i,1)
                if (redirect=="<<" && substr($0,i+1,1)=="-") { redirect="<<-"; i++ }
            } else if (c ~ /[;&|()]/) { word(); part() }
            else { s=s c; started=1 }
        }
        if (quote!="") { s=s "\034"; next }
        word(); part()
        if (first<=last) skipping=1
    }' <<< "$1"
}
