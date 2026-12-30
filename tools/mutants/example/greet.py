"""The smallest script worth breaking: a greeting that depends on the hour."""


def greet(name, hour):
    if hour < 12:
        word = 'Good morning'
    elif hour < 18:
        word = 'Good afternoon'
    else:
        word = 'Good evening'
    return f'{word}, {name.strip()}.'
