from datetime import date

def parse_period(value: str, frequency: str | None = None) -> date:
    token=str(value).strip()
    if len(token)==10: return date.fromisoformat(token)
    if len(token)==7 and token[4]=='-': return date(int(token[:4]),int(token[5:7]),1)
    if len(token)==4 and token.isdigit(): return date(int(token),1,1)
    if len(token)==6 and token.isdigit(): return date(int(token[:4]),int(token[4:6]),1)
    if len(token)==6 and token[4]=='Q': return date(int(token[:4]),(int(token[5])-1)*3+1,1)
    raise ValueError(f"Unsupported observation period {value!r}; add a source-specific calendar parser.")
