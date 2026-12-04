// Fitas da onda de voz. Depois de alterar, gere de novo o arquivo que a janela carrega:
//   qsb --qsbversion 64 --glsl "100 es,120,150" -o wave.frag.qsb wave.frag
#version 440

layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;

layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float phase;
    // Tamanho em pontos da tela
    float pixelWidth;
    float pixelHeight;
    // Volume de 0 a 1: do momento, recente e médio
    vec4 volume;
    vec4 colorA;
    vec4 colorB;
    vec4 colorC;
};

// Uma fita: linha nítida, brilho em volta e preenchimento suave até o centro. Devolve a cor já multiplicada pela opacidade
vec4 ribbon(vec2 p, vec3 color, float amplitude, float waves, float speed, float shift, float thickness)
{
    float x = p.x * 6.2832;
    float taper = pow(max(0.0, sin(p.x * 3.1416)), 1.6);
    float a = x * waves + phase * speed + shift;
    float b = x * waves * 0.53 - phase * speed * 0.7 + shift * 2.1;
    float y = taper * amplitude * (0.68 * sin(a) + 0.32 * sin(b));
    float slope = taper * amplitude * 6.2832 * waves * (0.68 * cos(a) + 0.17 * cos(b)) * pixelHeight / pixelWidth;
    float far = abs(p.y - y) * pixelHeight / sqrt(1.0 + slope * slope);

    float line = 1.0 - smoothstep(thickness * 0.5 - 0.5, thickness * 0.5 + 0.7, far);
    float glow = 0.40 * exp(-far / (pixelHeight * 0.07));
    float inside = p.y * sign(y) > 0.0 && abs(p.y) < abs(y) ? 0.46 * abs(p.y) / max(abs(y), 0.001) : 0.0;
    float edge = smoothstep(0.0, 0.12, p.x) * smoothstep(0.0, 0.12, 1.0 - p.x);
    float alpha = clamp(max(line, glow + inside), 0.0, 1.0) * edge;
    return vec4(color * alpha, alpha);
}

vec4 over(vec4 top, vec4 bottom)
{
    return top + bottom * (1.0 - top.a);
}

void main()
{
    vec2 p = vec2(qt_TexCoord0.x, qt_TexCoord0.y - 0.5);
    vec4 result = ribbon(p, colorC.rgb, 0.05 + 0.34 * volume.z, 1.15, 0.8, 2.4, 1.4);
    result = over(ribbon(p, colorB.rgb, 0.05 + 0.41 * volume.y, 1.75, -1.1, 0.9, 1.8), result);
    result = over(ribbon(p, colorC.rgb, 0.04 + 0.32 * volume.x, 2.60, 1.6, 4.2, 1.4), result);
    result = over(ribbon(p, colorA.rgb, 0.04 + 0.44 * volume.x, 1.45, 1.3, 0.0, 3.0), result);
    fragColor = result * qt_Opacity;
}
