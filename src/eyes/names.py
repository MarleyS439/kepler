"""
Nomes em português dos objetos que o modelo visual descreve em inglês ("a blue pen" vira "uma caneta azul").

O modelo de IA de 3B traduz mal nomes soltos ("pen" virou "pena", "smartphone" virou "móvel"), por isso os
objetos que as pessoas costumam mostrar à câmera ficam aqui. O que não estiver aqui vai para o modelo.
"""

from typing import Dict, Optional, Tuple

OBJECTS: Dict[str, str] = {
    "notebook": "um caderno", "spiral notebook": "um caderno", "notepad": "um bloco de notas", "journal": "um caderno",
    "pen": "uma caneta", "ballpoint pen": "uma caneta", "pencil": "um lápis", "marker": "um marcador", "highlighter": "um marca-texto",
    "smartphone": "um celular", "phone": "um celular", "cell phone": "um celular", "cellphone": "um celular", "mobile phone": "um celular",
    "iphone": "um celular", "book": "um livro", "magazine": "uma revista", "newspaper": "um jornal", "comic book": "um gibi",
    "mug": "uma caneca", "coffee mug": "uma caneca", "cup": "um copo", "coffee cup": "uma xícara", "cup of coffee": "uma xícara de café", "cup of tea": "uma xícara de chá",
    "glass of water": "um copo de água", "bottle of water": "uma garrafa de água", "glass": "um copo",
    "bottle": "uma garrafa", "water bottle": "uma garrafa de água", "can": "uma lata", "soda can": "uma lata de refrigerante",
    "glasses": "uns óculos", "pair of glasses": "uns óculos", "eyeglasses": "uns óculos", "sunglasses": "uns óculos de sol",
    "remote": "um controle remoto", "remote control": "um controle remoto", "tv remote": "um controle remoto",
    "controller": "um controle", "game controller": "um controle de videogame", "key": "uma chave", "keys": "umas chaves",
    "set of keys": "umas chaves", "wallet": "uma carteira", "purse": "uma bolsa", "bag": "uma bolsa", "backpack": "uma mochila",
    "box": "uma caixa", "small box": "uma caixinha", "card": "um cartão", "credit card": "um cartão", "business card": "um cartão de visita",
    "id card": "um documento", "document": "um documento", "paper": "um papel", "piece of paper": "uma folha de papel",
    "sheet of paper": "uma folha de papel", "envelope": "um envelope", "letter": "uma carta", "receipt": "um recibo",
    "medicine": "um remédio", "box of medicine": "uma caixa de remédio", "medicine box": "uma caixa de remédio",
    "pill bottle": "um frasco de remédio", "bottle of pills": "um frasco de remédio", "pills": "uns comprimidos",
    "headphones": "um fone de ouvido", "earphones": "um fone de ouvido", "earbuds": "um fone de ouvido", "headset": "um headset",
    "mouse": "um mouse", "computer mouse": "um mouse", "keyboard": "um teclado", "laptop": "um notebook", "tablet": "um tablet",
    "charger": "um carregador", "cable": "um cabo", "usb cable": "um cabo USB", "usb drive": "um pen drive", "flash drive": "um pen drive",
    "battery": "uma pilha", "calculator": "uma calculadora", "flashlight": "uma lanterna", "watch": "um relógio", "clock": "um relógio",
    "banana": "uma banana", "apple": "uma maçã", "orange": "uma laranja", "sandwich": "um sanduíche", "cookie": "um biscoito",
    "chocolate bar": "uma barra de chocolate", "toy": "um brinquedo", "stuffed animal": "um bicho de pelúcia",
    "teddy bear": "um ursinho de pelúcia", "doll": "uma boneca", "ball": "uma bola", "rubik's cube": "um cubo mágico", "cube": "um cubo",
    "scissors": "uma tesoura", "pair of scissors": "uma tesoura", "knife": "uma faca", "fork": "um garfo", "spoon": "uma colher",
    "plate": "um prato", "bowl": "uma tigela", "plant": "uma planta", "potted plant": "um vaso de planta", "flower": "uma flor",
    "picture": "uma foto", "photo": "uma foto", "photograph": "uma foto", "drawing": "um desenho", "painting": "um quadro",
    "umbrella": "um guarda-chuva", "hat": "um chapéu", "cap": "um boné", "shirt": "uma camiseta", "t-shirt": "uma camiseta",
    "shoe": "um sapato", "sneaker": "um tênis", "toothbrush": "uma escova de dentes", "hairbrush": "uma escova de cabelo",
    "brush": "uma escova", "comb": "um pente", "mirror": "um espelho", "candle": "uma vela", "lighter": "um isqueiro",
    "coin": "uma moeda", "money": "dinheiro", "bill": "uma nota", "guitar": "um violão", "screwdriver": "uma chave de fenda",
    "hammer": "um martelo", "tape": "uma fita", "sticker": "um adesivo", "cat": "um gato", "kitten": "um gatinho", "dog": "um cachorro",
    "puppy": "um filhote de cachorro", "baby": "um bebê", "camera": "uma câmera", "game": "um jogo", "video game": "um videogame",
}
# Cor no masculino e no feminino
COLORS: Dict[str, Tuple[str, str]] = {
    "black": ("preto", "preta"), "white": ("branco", "branca"), "red": ("vermelho", "vermelha"), "blue": ("azul", "azul"),
    "green": ("verde", "verde"), "yellow": ("amarelo", "amarela"), "pink": ("rosa", "rosa"), "purple": ("roxo", "roxa"),
    "gray": ("cinza", "cinza"), "grey": ("cinza", "cinza"), "orange": ("laranja", "laranja"), "brown": ("marrom", "marrom"),
    "silver": ("prateado", "prateada"), "golden": ("dourado", "dourada"), "gold": ("dourado", "dourada"),
}
# Palavras que não mudam o objeto
_SKIP = {"small", "little", "tiny", "large", "big", "medium", "old", "new", "dark", "light", "bright", "plastic", "paper",
         "metal", "wooden", "open", "closed", "white-colored"}


def portuguese(thing: str) -> Optional[str]:
    """O nome em português, com artigo e cor; None se o objeto não estiver no dicionário."""
    thing = thing.lower().replace("-colored", "")
    found = _match(thing.split())
    if found is None and " of " in thing:
        # "picture of a cat" é uma foto, não um gato; "box of medicine" já foi achado inteiro
        before, after = thing.split(" of ", 1)
        found = _match(before.split()) or _match(after.removeprefix("a ").removeprefix("an ").split())
    return found


def _match(words: list) -> Optional[str]:
    colors = []
    for index, word in enumerate(words):
        rest = " ".join(words[index:])
        # "orange" é fruta sozinho e cor antes de outra palavra
        if rest in OBJECTS:
            return _with_colors(OBJECTS[rest], colors)
        if word == "of":
            break
        if word in COLORS:
            colors.append(word)
        elif word not in _SKIP:
            # Palavra desconhecida antes do nome ("spiral", "leather"): tenta o resto sem ela
            continue
    return None


def _with_colors(name: str, colors: list) -> str:
    article = name.split()[0]
    if not colors or article in ("uns", "umas") or article not in ("um", "uma"):
        return name
    feminine = article == "uma"
    return f"{name} {' e '.join(COLORS[color][feminine] for color in colors)}"
