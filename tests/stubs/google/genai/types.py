class Content:
    def __init__(self, role, parts): self.role, self.parts = role, parts
class Part:
    def __init__(self, text): self.text = text
class GenerateContentConfig:
    def __init__(self, **kw): self.kw = kw
